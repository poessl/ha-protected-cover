"""Own the active policy, source subscriptions and serialized dispatch."""

import asyncio
import logging
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util.hass_dict import HassKey

from .conditions import Rule, compile_rule
from .protection import Bounds, bounds, evaluate
from .source import DOMAIN, MOVING, STATIONARY, Source, resolve

_LOGGER = logging.getLogger(__name__)
DEFAULT_MOVEMENT_TIMEOUT = 3
MAX_MOVEMENT_TIMEOUT = 30
STOP_TIMEOUT = 3


@dataclass(frozen=True)
class Snapshot:
    source: str
    behavior: str
    mode: str
    failure: str
    default_min: object
    default_max: object
    movement_timeout: float
    rules: tuple[tuple[str, dict[str, Any]], ...]


@dataclass(frozen=True)
class Movement:
    source_id: str
    target: int
    task: asyncio.Task[None]


@dataclass(frozen=True)
class StopRequest:
    source_id: str
    immediate: asyncio.Future[None]
    finished: asyncio.Task[None]


def error(reason: str) -> HomeAssistantError:
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=reason)


class _ConditionPolling:
    """Share one Core timer among covers whose conditions need polling."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._listeners: set[Callable[[], None]] = set()
        self._cancel: Callable[[], None] | None = None

    @callback
    def update(self, listener: Callable[[], None], needed: bool) -> None:
        if needed:
            self._listeners.add(listener)
        else:
            self._listeners.discard(listener)
        if self._listeners and self._cancel is None:
            self._cancel = async_track_time_interval(
                self.hass, self._tick, timedelta(seconds=1), name=DOMAIN
            )
        elif not self._listeners and self._cancel is not None:
            self._cancel()
            self._cancel = None

    @callback
    def _tick(self, _: datetime) -> None:
        for listener in self._listeners:
            listener()


_POLLING = HassKey[_ConditionPolling](DOMAIN)


class Runtime:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        if _POLLING not in hass.data:
            hass.data[_POLLING] = _ConditionPolling(hass)
        self._polling = hass.data[_POLLING]
        self._unsubscribe_conditions: list[Callable[[], None]] = []
        self.source = Source()
        self.snapshot: Snapshot | None = None
        self.rules: tuple[Rule, ...] = ()
        self._default = Bounds()
        self.policy = evaluate((), "fail_closed")
        self.action: str | None = None
        self.target: int | None = None
        self._target_context: str | None = None
        self._target_bounds = Bounds()
        self._lock = asyncio.Lock()
        self._generation = 0
        self._intent = 0
        self._movement: Movement | None = None
        self._stop_request: StopRequest | None = None
        self._closed = False
        self._failed_config = False
        self._stopped = False
        self._suppressed = True
        self._corrected = False
        self._stop_failed = False
        self._awaiting_stationary: State | None = None
        self._task: asyncio.Task | None = None
        self._reconciliations: set[asyncio.Task] = set()
        self._dirty = False
        self._observed_policy = False
        self._unsubscribe_states: Callable[[], None] | None = None
        self._unsubscribe_registry = hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_event
        )
        self.publish: Callable[[], None] = lambda: None

    def _read_snapshot(self) -> Snapshot:
        data = self.entry.data
        return Snapshot(
            data["source_entity_registry_id"],
            data["violation_behavior"],
            data["enforcement_mode"],
            data["failure_policy"],
            data.get("default_min_position", 0),
            data.get("default_max_position", 100),
            self.movement_timeout,
            tuple(
                (subentry.subentry_id, deepcopy(dict(subentry.data)))
                for subentry in self.entry.subentries.values()
                if subentry.subentry_type == "restriction"
            ),
        )

    @property
    def mode(self) -> str:
        return self.entry.data["enforcement_mode"]

    @property
    def movement_timeout(self) -> float:
        return self.entry.data.get("movement_timeout", DEFAULT_MOVEMENT_TIMEOUT)

    @property
    def _pending_stop(self) -> StopRequest | None:
        stop = self._stop_request
        if (
            stop is not None
            and not stop.finished.done()
            and stop.source_id == self.entry.data["source_entity_registry_id"]
        ):
            return stop
        return None

    @property
    def _current_movement(self) -> Movement | None:
        move = self._movement
        if (
            move is not None
            and not move.task.done()
            and move.source_id == self.entry.data["source_entity_registry_id"]
        ):
            return move
        return None

    @property
    def block(self) -> str | None:
        if (
            self._closed
            or self._failed_config
            or self.snapshot != self._read_snapshot()
        ):
            return "configuration_pending"
        if not self.source.available:
            return "source_unavailable"
        if self.mode != "passive" and not self.source.reactive:
            return "enforcement_degraded"
        return self.policy.blocked

    @property
    def status(self) -> str:
        if self.block:
            return self.block
        if self.policy.failed:
            return "indeterminate"
        if self.source.actual is not None and not self.policy.bounds.contains(
            self.source.actual
        ):
            return "outside_range"
        return "ready"

    async def reconcile(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._reconciliations.add(task)
        candidate = self._read_snapshot()
        self._generation += 1
        generation = self._generation
        self._intent += 1
        self.changed()
        rules = []
        subscriptions = []
        committed = False
        rule_id = None
        try:
            default = bounds(candidate.default_min, candidate.default_max)
            for rule_id, data in candidate.rules:
                if data.get("enabled", True):
                    rule = await compile_rule(hass, rule_id, data, default)
                    rules.append(rule)
                    subscriptions.append(
                        await rule.checker.async_track_changes(self.changed)
                    )
            async with self._lock:
                if (
                    self._closed
                    or generation != self._generation
                    or candidate != self._read_snapshot()
                ):
                    return
                old_rules = self.rules
                old_subscriptions = self._unsubscribe_conditions
                self._unsubscribe_conditions = subscriptions
                self.rules = tuple(rules)
                self._default = default
                self.snapshot = candidate
                self._failed_config = False
                committed = True
                self._subscribe_source()
                self._polling.update(
                    self.changed, any(rule.checker.needs_polling for rule in rules)
                )
                for unsubscribe in old_subscriptions:
                    unsubscribe()
                for rule in old_rules:
                    rule.checker.async_unload()
        except Exception:
            if generation == self._generation and not self._closed:
                self._failed_config = True
                _LOGGER.warning(
                    "Unable to activate rule configuration for %s (%s), rule %s",
                    entry.title,
                    entry.entry_id,
                    rule_id,
                    exc_info=True,
                )
        finally:
            self._reconciliations.discard(task)
            if not committed:
                for unsubscribe in subscriptions:
                    unsubscribe()
                for rule in rules:
                    rule.checker.async_unload()
            self.changed()

    @callback
    def _registry_event(self, event: Event[Any]) -> None:
        if (
            resolve(self.hass, self.entry.data["source_entity_registry_id"]).entity_id
            != self.source.entity_id
        ):
            self._subscribe_source()
            self.changed()

    @callback
    def _subscribe_source(self) -> None:
        if self._unsubscribe_states:
            self._unsubscribe_states()
            self._unsubscribe_states = None
        self._refresh_source()
        if self.source.entity_id and not self._closed:
            self._unsubscribe_states = async_track_state_change_event(
                self.hass, [self.source.entity_id], self._state_event
            )

    @callback
    def _state_event(self, event: Event[Any]) -> None:
        self.changed()

    @callback
    def _refresh_source(self) -> None:
        source = resolve(self.hass, self.entry.data["source_entity_registry_id"])
        if source.entity_id != self.source.entity_id:
            self._intent += 1
            self.target = None
            self._target_context = None
            self._stopped = self._corrected = self._stop_failed = False
            self._suppressed = True
            self._observed_policy = False
            self._awaiting_stationary = None
        if source.state is not self.source.state and source.state:
            if source.motion in STATIONARY:
                if source.state is not self._awaiting_stationary:
                    self._awaiting_stationary = None
                    self._stopped = self._stop_failed = False
                if self.source.motion in MOVING or source.actual == self.target:
                    self.target = None
            elif source.motion in MOVING and self._target_context not in (
                source.state.context.id,
                source.state.context.parent_id,
            ):
                self.target = None
        self.source = source

    @callback
    def _refresh(self) -> None:
        self._refresh_source()
        policy = evaluate(
            (rule.evaluate() for rule in self.rules),
            self.entry.data["failure_policy"],
            self._default,
        )
        if policy != self.policy and self._observed_policy:
            self._suppressed = False
            self._corrected = False
        self._observed_policy |= (
            self.snapshot is not None and self.source.reactive and not policy.failed
        )
        self.policy = policy
        if self.source.actual is not None and policy.bounds.contains(
            self.source.actual
        ):
            self._corrected = False

    @callback
    def changed(self) -> None:
        if self._closed:
            return
        self._dirty = True
        if not self._task or self._task.done():
            self._task = self.hass.async_create_task(
                self._react(), "protected cover policy check", eager_start=False
            )

    async def _react(self) -> None:
        while self._dirty and not self._closed:
            self._dirty = False
            self._refresh()
            self.publish()
            if self.mode != "passive" and not self._pending_stop:
                try:
                    await self._enforce()
                except HomeAssistantError:
                    self.publish()

    async def _enforce(self) -> None:
        source, bounds = self.source, self.policy.bounds
        actual = source.actual
        movement = self._current_movement
        target = movement.target if movement is not None else self.target
        moving_or_pending = source.motion in MOVING or target is not None
        if moving_or_pending:
            if target is not None:
                unsafe = not bounds.contains(target)
                if actual is None and bounds != self._target_bounds:
                    unsafe = True
                elif (
                    actual is not None
                    and actual < bounds.low
                    and source.motion == "closing"
                ):
                    unsafe = True
                elif (
                    actual is not None
                    and actual > bounds.high
                    and source.motion == "opening"
                ):
                    unsafe = True
            else:
                unsafe = (source.motion == "opening" and bounds.high < 100) or (
                    source.motion == "closing" and bounds.low > 0
                )
                unsafe |= actual is not None and not bounds.contains(actual)
            if (self.block or unsafe) and source.stop and not self._stopped:
                self._intent += 1
                stop = self._start_stop(Context(), "automatic_stop")
                await asyncio.shield(stop.immediate)
            return
        if (
            self.mode == "corrective"
            and not self.block
            and not self.policy.failed
            and not self._suppressed
            and not self._corrected
            and not self._stop_failed
            and self._awaiting_stationary is None
            and source.motion in STATIONARY
            and actual is not None
            and not bounds.contains(actual)
        ):
            self._corrected = True
            self.entry.async_create_task(
                self.hass, self._correct(bounds.clamp(actual)), "correct cover position"
            )

    async def _correct(self, target: int) -> None:
        try:
            await self._send_move(Context(), "corrected", target)
        except HomeAssistantError:
            pass

    async def move(self, requested: int, context: Context | None) -> int:
        intent = self._intent
        source_before_wait = self.entry.data["source_entity_registry_id"]
        async with self._lock:
            if intent == self._intent and (stop := self._pending_stop):
                done, _ = await asyncio.wait(
                    (stop.finished,), timeout=self.movement_timeout
                )
                if not done:
                    raise error("source_busy")
            self._refresh()
            if (
                intent != self._intent
                or source_before_wait != self.entry.data["source_entity_registry_id"]
            ):
                raise error("superseded")
            reason = self.block
            if reason:
                self.action = reason
                self.publish()
                raise error(reason)
            if self._current_movement:
                raise error("source_busy")
            target, reason = self.policy.target(
                requested, self.entry.data["violation_behavior"]
            )
            if target is None:
                self.action = reason
                self.publish()
                raise error(reason)
            self._suppressed = False
            if (
                self.source.actual == target
                and self.source.motion in STATIONARY
                and self.target is None
            ):
                self.action = "unchanged"
                self.publish()
                return target
            self._stopped = False
            self._stop_failed = False
            self._awaiting_stationary = None
            await self._send_move(context or Context(), reason, target)
            return target

    async def stop(self, context: Context | None) -> None:
        self._intent += 1
        self._refresh()
        self._suppressed = True
        if self._closed or not self.source.stop:
            raise error("stop_unavailable")
        stop = self._pending_stop or self._start_stop(context or Context(), "stopped")
        await asyncio.shield(stop.immediate)

    @callback
    def _start_stop(self, context: Context, reason: str) -> StopRequest:
        source_id = self.entry.data["source_entity_registry_id"]
        movement = self._current_movement
        self._stopped = True
        if self.source.motion in MOVING or self.target is not None or movement:
            self._awaiting_stationary = self.source.state
        self.target = None
        self._target_context = None
        immediate = self.hass.loop.create_future()
        immediate.add_done_callback(self._consume_result)
        finished = self.entry.async_create_background_task(
            self.hass,
            self._stop_sequence(source_id, context, reason, immediate, movement),
            "send cover Stop",
        )
        self._stop_request = StopRequest(source_id, immediate, finished)
        return self._stop_request

    @staticmethod
    def _consume_result(task: asyncio.Future[None]) -> None:
        if not task.cancelled():
            task.exception()

    async def _stop_sequence(
        self,
        source_id: str,
        context: Context,
        reason: str,
        immediate: asyncio.Future[None],
        movement: Movement | None,
    ) -> None:
        try:
            await self._send_stop(source_id, context, reason, immediate)
            if movement is not None:
                # The caller may have timed out. Use the actual service completion.
                await asyncio.wait((movement.task,))
                await self._send_stop(source_id, context, reason)
        finally:
            if not immediate.done():
                immediate.cancel()
            self.changed()

    async def _send_stop(
        self,
        source_id: str,
        context: Context,
        reason: str,
        response: asyncio.Future[None] | None = None,
    ) -> None:
        source = resolve(self.hass, source_id)
        if self._closed or source_id != self.entry.data["source_entity_registry_id"]:
            return
        if not source.stop:
            if response is not None:
                response.set_exception(error("stop_unavailable"))
            else:
                _LOGGER.warning(
                    "Source unavailable for follow-up Stop on %s", self.entry.title
                )
            return
        assert source.entity_id is not None

        def timed_out() -> None:
            _LOGGER.warning(
                "Source command stop_cover timed out after %gs for %s",
                STOP_TIMEOUT,
                source.entity_id,
            )
            self._stop_result(source_id, "source_failure", failed=True)
            if response is not None:
                response.set_exception(error("source_failure"))

        deadline = self.hass.loop.call_later(STOP_TIMEOUT, timed_out)
        try:
            await self._dispatch(source.entity_id, "stop_cover", context, reason)
        except Exception as exc:
            _LOGGER.warning(
                "Source command stop_cover failed for %s",
                source.entity_id,
                exc_info=True,
            )
            self._stop_result(source_id, "source_failure", failed=True)
            if response is not None and not response.done():
                failure = error("source_failure")
                failure.__cause__ = exc
                response.set_exception(failure)
        else:
            self._stop_result(source_id, reason, failed=False)
            if response is not None and not response.done():
                response.set_result(None)
        finally:
            deadline.cancel()

    @callback
    def _stop_result(self, source_id: str, reason: str, *, failed: bool) -> None:
        if (
            not self._closed
            and source_id == self.entry.data["source_entity_registry_id"]
        ):
            self._stop_failed = failed
            self.action = reason
            self.publish()

    async def _send_move(self, context: Context, reason: str, target: int) -> None:
        source_id = self.entry.data["source_entity_registry_id"]
        entity_id = self.source.entity_id
        assert entity_id is not None
        intent = self._intent
        timeout = self.movement_timeout
        self.target = target
        self._target_bounds = self.policy.bounds
        self._target_context = context.id
        task = self.entry.async_create_background_task(
            self.hass,
            self._dispatch(entity_id, "set_cover_position", context, reason, target),
            "send cover movement",
        )
        self._movement = Movement(source_id, target, task)
        deadline = asyncio.timeout(timeout)
        try:
            async with deadline:
                await asyncio.shield(task)
        except Exception as exc:
            if deadline.expired():
                _LOGGER.warning(
                    "Source command set_cover_position timed out after %gs for %s (position=%s)",
                    timeout,
                    entity_id,
                    target,
                )
            else:
                _LOGGER.warning(
                    "Source command set_cover_position failed for %s (position=%s)",
                    entity_id,
                    target,
                    exc_info=True,
                )
            if (
                intent == self._intent
                and self._movement
                and self._movement.task is task
            ):
                self.action = "source_failure"
                self.publish()
            raise error("source_failure") from exc
        else:
            if (
                intent == self._intent
                and self._movement
                and self._movement.task is task
            ):
                self.action = reason
                self.publish()
        finally:
            if task.done():
                self._movement_finished(task)
            else:
                task.add_done_callback(self._movement_finished)

    @callback
    def _movement_finished(self, task: asyncio.Task[None]) -> None:
        failed = task.cancelled() or task.exception() is not None
        if self._movement is not None and self._movement.task is task:
            if (
                failed
                and self._movement.source_id
                == self.entry.data["source_entity_registry_id"]
            ):
                self.target = None
                self._target_context = None
            self._movement = None
            self.changed()

    async def _dispatch(
        self,
        entity_id: str,
        service: str,
        context: Context,
        reason: str,
        target: int | None = None,
    ) -> None:
        data: dict[str, Any] = {"entity_id": entity_id}
        if target is not None:
            data["position"] = target
        _LOGGER.debug(
            "Sending source command %s to %s (position=%s, reason=%s)",
            service,
            entity_id,
            target,
            reason,
        )
        await self.hass.services.async_call(
            "cover", service, data, blocking=True, context=context
        )

    @callback
    def close(self) -> None:
        self._closed = True
        self._intent += 1
        self._unsubscribe_registry()
        if self._unsubscribe_states:
            self._unsubscribe_states()
        if self._task:
            self._task.cancel()
        for reconciliation in self._reconciliations:
            reconciliation.cancel()
        self._polling.update(self.changed, False)
        for unsubscribe in self._unsubscribe_conditions:
            unsubscribe()
        for rule in self.rules:
            rule.checker.async_unload()
        self.publish = lambda: None
