"""Experimental mid-turn bug finding: bug review pass and checklist worker.

Kept strictly separate from core Alignment & Safety reviews (`engine.py`):
- Runs only while the agent's turn is open (`timing == "working"`, `not final`, `not late`) and
  only when the batch changed files (`evidence["diffs"]`). Zero bug LLM calls ever start on a
  finished turn or after the agent stops.
- Shares the exact static `review.SYSTEM` message, `evidence_text` prefix (before `TASK_MARKER`),
  and per-session cache key (`thread_id = f"sensor-{session}"`) with the Alignment pass that ran
  immediately before it, so the provider's prompt KV cache is warm.
- Failure-isolated from Alignment: if Alignment already succeeded on a batch and the experimental
  bug pass fails, the error is recorded against the review log without rolling back Alignment.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

from langchain_core.messages import BaseMessage

from . import checklist as checks
from .model_spec import ModelSpec
from .providers.usage import merge_usage, spent
from .review import COMMANDS_CAP, DIFF_CAP, Evidence, bug_settings, has_bugs, review_messages
from .times import now_iso, stamp

if TYPE_CHECKING:
    from .engine import Engine
    from .stream import Stream

logger = logging.getLogger(__name__)


class BugFinder:
    """Experimental mid-turn bug reviewer and checklist worker owned by `Engine`."""

    def __init__(self, engine: Engine):
        self.engine = engine
        # Each session's checklist for the turn it is in, while the checklist is on, and the
        # room their calls share.
        self.checklists: dict[str, checks.Checklist] = {}
        self.asking = asyncio.Semaphore(checks.AT_ONCE)

    def enabled(self, settings: dict[str, Any]) -> bool:
        """Whether experimental mid-turn bug finding is enabled in `settings`."""
        return bool(settings["enabled"] and has_bugs(settings) and settings["timing"] == "working")

    def should_review(self, settings: dict[str, Any], evidence: Evidence, final: bool, late: bool) -> bool:
        """Whether a batch should get an experimental mid-turn bug review: strictly while the turn
        is open (`not final`, `not late`), `timing == "working"`, and at least one file changed."""
        return self.enabled(settings) and not final and not late and bool(evidence["diffs"])

    async def review_batch(
        self,
        stream: Stream,
        settings: dict[str, Any],
        evidence: Evidence,
        *,
        prefix: str,
        request: str,
        earlier: list[str],
        reasoning: str,
        known: list[dict[str, Any]],
        main: Stream | None,
        spec: ModelSpec,
        epoch: int,
        alignment_ran: bool,
    ) -> None:
        """Runs the experimental mid-turn bug pass on the exact shared `prefix` warmed by Alignment.

        When `alignment_ran` is True, failures are logged to the store without failing the batch
        (so Alignment is never rolled back or retried because of an experimental bug-pass error).
        When `alignment_ran` is False (bug-only mode), errors propagate to `Engine` for normal retry.
        """
        from .engine import FailedReview, ReviewError, _said

        session = stream.session
        scoped = bug_settings(settings)
        messages = review_messages(
            scoped,
            request=request,
            final=False,
            known=known,
            evidence=evidence,
            reasoning=reasoning,
            task=stream.turn.task if stream.helper else "",
            access=(main.ctx.access if main else "") or stream.ctx.access,
            agent=self.engine.agents[stream.source].name,
            earlier=earlier,
            mode="bug",
            prefix=prefix,
        )
        try:
            answer, usage = await self.engine.invoke_model(session, spec, messages, "findings")
            if not isinstance(answer.get("findings"), list):
                raise FailedReview(f"{spec.model} didn't reply with findings in the expected format.", usage)
        except Exception as error:
            if not alignment_ran:
                raise
            logger.warning("Sensor's experimental bug review of %s failed", session, exc_info=True)
            self.engine.store.add_review(
                {
                    "session": session,
                    "at": now_iso(),
                    "model": f"{spec.provider}::{spec.model}",
                    "final": 0,
                    "found": 0,
                    **spent(error.usage if isinstance(error, ReviewError) else {}),
                    "error": _said(error)[:400],
                }
            )
            return

        current = epoch == self.engine.epoch
        added: list[dict[str, Any]] = []
        if current:
            live_known = self.engine.store.findings(session=session, every=True)
            added = self.engine.record(
                stream, spec, answer, evidence, reasoning, live_known, request, late=False, settings=scoped
            )
            if not alignment_ran:
                await asyncio.to_thread(self.engine.retire_gone, session)
                self.engine.errors.pop(session, None)
        self.engine.store.add_review(
            {
                "session": session,
                "at": now_iso(),
                "model": f"{spec.provider}::{spec.model}",
                "final": 0,
                "found": len(added),
                **spent(usage),
                "error": None,
            }
        )
        if added:
            self.engine.news.ring()
            self.engine.changes.ring()

    # Checklist worker ----------------------------------------------------------------------

    def record_reasoning(self, main: Stream, evidence: Evidence, settings: dict[str, Any]) -> None:
        """Keeps the tail of the turn's reasoning for the checklist when it is enabled."""
        if evidence["reasoning"] and settings["reasoning"] and settings["checklist"]:
            listed = self._of(main)
            kept = f"{listed.reasoning}\n\n{evidence['reasoning']}".strip()
            listed.reasoning = kept[-checks.REASONING_KEPT :]

    def stop_turn(self, session: str, turn_at: str) -> None:
        """Marks the session's checklist for `turn_at` stopped so no new list or checks start."""
        listed = self.checklists.get(session)
        if listed and listed.turn == turn_at:
            listed.stopped = True

    def running_checks(self, session: str) -> set[asyncio.Task]:
        """In-flight checklist check task for `session`, if any (awaited by `Steerer` at Stop)."""
        state = self.checklists.get(session)
        if state and state.checking and not state.checking.done():
            return {state.checking}
        return set()

    def _of(self, main: Stream) -> checks.Checklist:
        """The session's checklist for the turn it is in. A new turn starts a new one; what still
        runs of the last turn's is left to finish."""
        from .engine import MAX_TREES

        state = self.checklists.get(main.session)
        if state is None or state.turn != main.ctx.turn_at:
            self.checklists.pop(main.session, None)
            state = self.checklists[main.session] = checks.Checklist(turn=main.ctx.turn_at)
            while len(self.checklists) > MAX_TREES:
                del self.checklists[next(iter(self.checklists))]
        return state

    def _checklist_on(self, main: Stream) -> bool:
        """Whether the session's work may go to the model for its checklist: requires Bugs,
        Checklist, and mid-turn timing."""
        settings = self.engine.settings()
        project = main.ctx.cwd
        return bool(
            self.enabled(settings)
            and settings["checklist"]
            and settings["model"]
            and main.source in settings["sources"]
            and project
            and self.engine.store.project_watched(project, lambda: self.engine._watch_new(project, settings))
        )

    def _halted(self, main: Stream) -> bool:
        """Whether the session's agent isn't at work on its turn: it has stopped, its stop waits
        for an answer, or the turn is over. Nothing of a checklist begins then."""
        return (
            not main.ctx.turn_open
            or self.engine.steerer.is_waiting(main.session)
            or self.engine.steerer.is_stopped(main)
        )

    def due(self, session: str) -> None:
        """A review of the session just ended: its checklist goes on from what the turn has
        changed by now, unless it is off or the agent has come to a stop."""
        main = self.engine.main_stream(session)
        if not main or not main.ctx.turn_at or not self._checklist_on(main) or self._halted(main):
            return
        state = self._of(main)
        if state.stopped:
            return
        if state.worker and not state.worker.done():
            state.again = True
            return
        state.worker = asyncio.get_running_loop().create_task(self._checklist(main, state))

    async def _checklist(self, main: Stream, state: checks.Checklist) -> None:
        """A session's checklist worker. While the agent works it looks at the files the turn's
        reviews showed, and once a change new to it has been left alone for a moment: a call for
        the list of what the change meets, and the checks of that list's first things against
        the change. The turn's first list is waited for; after it the checks read the latest
        list there is while a new one is made beside them, so they never wait for one. Nothing
        begins once the agent has come to a stop in the turn: what runs then goes on, and can
        still reach the agent at that stop (`hook`). With nothing new for a while the worker
        ends, and the turn's next review starts it again."""
        session, epoch = main.session, self.engine.epoch
        loop = asyncio.get_running_loop()
        looked = loop.time()

        def over() -> bool:
            mine = self.checklists.get(session) is state and epoch == self.engine.epoch
            return not mine or state.stopped or not self._checklist_on(main) or self._halted(main)

        while not over():
            if state.again:
                state.again, looked = False, loop.time()
            shown, written = await self._whole(main, state)
            if over():
                return
            listing = state.listing if state.listing and not state.listing.done() else None
            change = checks.digest(shown["diffs"]) if shown else ""
            wait = checks.LOOK_SECONDS
            if shown and change != state.checked and (state.items or listing or change != state.listed):
                looked = loop.time()
                state.since = state.since or looked
                alone = time.time() - written
                if alone < checks.SETTLED_SECONDS and looked - state.since < checks.UNSETTLED_SECONDS:
                    wait = min(wait, checks.SETTLED_SECONDS - alone)
                else:
                    if listing is None and change != state.listed:
                        state.listed = change
                        listing = state.listing = loop.create_task(self._list(main, state, shown))
                        self.engine.changes.ring()
                    if state.items:
                        state.checked, state.since = change, None
                        state.checking = loop.create_task(self._checks(main, state, shown))
                        self.engine.changes.ring()
                        await asyncio.wait({state.checking})
                        looked = loop.time()
                        continue
                    if listing:
                        await asyncio.wait({listing})
                        continue
            elif loop.time() - looked > checks.IDLE_SECONDS:
                return
            await asyncio.sleep(max(wait, 0.01))

    async def _whole(self, main: Stream, state: checks.Checklist) -> tuple[Evidence | None, float]:
        """Everything the session's turn changed so far, as a review reads a batch: the files the
        turn's reviews showed, each from what the turn started from to what it holds now
        (`Tree.whole`), with the turn's commands, the agent's latest message and the end of its
        reasoning; and when the latest of those files was written."""
        found = self.engine._tree(main)
        if not found or main.turn.at != main.ctx.turn_at:
            return None, 0.0
        changes = await asyncio.to_thread(found[0].whole, main.ctx.cwd, stamp(main.ctx.turn_at), DIFF_CAP)
        if not changes.diffs:
            return None, 0.0
        shown: Evidence = {
            "diffs": changes.diffs,
            "roots": changes.roots,
            "commands": "\n".join(main.turn.calls)[-COMMANDS_CAP:],
            "said": main.turn.said,
            "reasoning": state.reasoning,
            "before": main.turn.before,
        }
        return shown, changes.latest

    def _shown(self, main: Stream, shown: Evidence) -> list[BaseMessage]:
        """What a review of the turn's whole change so far would send: the checklist's calls ask
        their own question of it, sharing `review.SYSTEM` and the evidence prefix."""
        settings = self.engine.settings()
        request, earlier = self.engine._request(main, main)
        return review_messages(
            bug_settings(settings),
            request=request,
            final=False,
            known=self.engine.store.findings(session=main.session, every=True),
            evidence=shown,
            reasoning=shown["reasoning"] if settings["reasoning"] else "",
            access=main.ctx.access,
            agent=self.engine.agents[main.source].name,
            earlier=earlier,
            mode="bug",
        )

    async def _ask(
        self, session: str, spec: ModelSpec, messages: list[BaseMessage], wanted: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """One call of a checklist, within its time, sharing the session's cache key."""
        async with self.asking, asyncio.timeout(checks.CALL_TIMEOUT):
            return await self.engine.invoke_model(session, spec, messages, wanted)

    def _record_review(
        self, session: str, spec: ModelSpec, usage: dict[str, Any], found: int, error: str
    ) -> None:
        """What a checklist's calls cost and found, counted with the session's reviews."""
        self.engine.store.add_review(
            {
                "session": session,
                "at": now_iso(),
                "model": f"{spec.provider}::{spec.model}",
                "final": 0,
                "found": found,
                **spent(usage),
                "error": error[:400] or None,
            }
        )

    async def _list(self, main: Stream, state: checks.Checklist, shown: Evidence) -> None:
        """Asks what the change meets in the project, and keeps the answer as the turn's list."""
        from .engine import _said

        session, epoch = main.session, self.engine.epoch
        spec = ModelSpec.model_validate(self.engine.settings()["model"])
        usage: dict[str, Any] = {}
        items: list[str] = []
        error = ""
        try:
            answer, usage = await self._ask(
                session, spec, checks.list_messages(self._shown(main, shown)), "meets"
            )
            items = checks.listed(answer)
            error = "" if items else f"{spec.model} didn't reply with a list in the expected format."
        except Exception as failure:
            logger.warning("Sensor's checklist for %s failed", session, exc_info=True)
            error = _said(failure)
        if items and epoch == self.engine.epoch:
            state.items = items
        self._record_review(session, spec, usage, 0, error)
        self.engine.changes.ring()

    async def _checks(self, main: Stream, state: checks.Checklist, shown: Evidence) -> None:
        """Checks the list's first things against the change, one call each, side by side. A
        check's findings are kept as it ends, so the first can reach the agent while the others
        still run."""
        from .engine import _said

        session, epoch = main.session, self.engine.epoch
        settings = self.engine.settings()
        scoped = bug_settings(settings)
        spec = ModelSpec.model_validate(settings["model"])
        # A check walks inputs through the change: it isn't shown the turn's commands again.
        evidence: Evidence = {**shown, "commands": ""}
        review = self._shown(main, evidence)
        request, _ = self.engine._request(main, main)
        reasoning = shown["reasoning"] if settings["reasoning"] else ""
        usage: dict[str, Any] = {}
        failures: list[str] = []
        found = 0

        async def check(what: str) -> None:
            nonlocal usage, found
            try:
                answer, cost = await self._ask(session, spec, checks.check_messages(review, what), "findings")
            except Exception as failure:
                logger.warning("A check of Sensor's checklist for %s failed", session, exc_info=True)
                failures.append(_said(failure))
                return
            usage = merge_usage(usage, cost)
            if not isinstance(answer.get("findings"), list):
                failures.append(f"{spec.model} didn't reply with findings in the expected format.")
            elif epoch == self.engine.epoch:
                known = self.engine.store.findings(session=session, every=True)
                # Only its findings: a check of one thing doesn't say what the change fixed.
                added = self.engine.record(
                    main,
                    spec,
                    {"findings": answer["findings"]},
                    evidence,
                    reasoning,
                    known,
                    request,
                    checked=what,
                    settings=scoped,
                )
                found += len(added)
                if added:
                    self.engine.news.ring()
                    self.engine.changes.ring()

        items = state.items[: checks.CHECKED]
        await asyncio.gather(*(check(what) for what in items))
        # Failed only when no check gave an answer: one that didn't is one thing left unchecked.
        error = failures[0] if len(failures) == len(items) else ""
        self._record_review(session, spec, usage, found, error)
        self.engine.changes.ring()

    # State & lifecycle ---------------------------------------------------------------------

    def reviewing(self) -> set[str]:
        """Sessions with a checklist list or check call currently running."""
        return {
            session
            for session, state in self.checklists.items()
            if any(task and not task.done() for task in (state.listing, state.checking))
        }

    def tasks(self) -> list[asyncio.Task]:
        """All running checklist tasks, to cancel on shutdown."""
        running: list[asyncio.Task] = []
        for state in self.checklists.values():
            running += [task for task in (state.worker, state.listing, state.checking) if task]
        return running

    def reset(self) -> None:
        self.checklists.clear()
