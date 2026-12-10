"""Runbook Compiler (blueprint F13).

Runbooks stay Markdown for people and for retrieval. Each remediation step a responder would take is also written
as a fenced ``aegis-action`` block of YAML::

    ```aegis-action
    id: restart-leaking-service
    when: [db_pool_exhaustion]
    action: rollout_restart
    why: Releases leaked connections at once; the leak returns until the code is fixed.
    verify: [db_pool_utilisation, latency_p95]
    ```

* ``id``: unique within the runbook (lower-case, digits and dashes).
* ``when``: the fault classes the step addresses. Each must be listed in the runbook's front matter. Default: all
  of the runbook's fault classes.
* ``action`` and ``params``: a catalogue action and its parameters, validated by the catalogue's strict models.
* ``why``: the rationale shown to the approver.
* ``verify``: allowlisted telemetry templates that must recover. Default: the catalogue's ``fixes`` for the action.

The target is never written in a runbook. A step always acts on the root-cause component, and it applies only when
that component is one of the runbook's ``services`` and inside the remediation scope. The compiler checks every
step against the action catalogue and the remediation policy (in dry-run, with the configured scope). It records
the risk tier and the approval each step will need. The result is a typed plan that the deterministic planner
uses. Every compiled step still goes through the same sanitising, pre-flight, policy, approval and verification
as any other proposal: compiling grants nothing.

Block text is data, not instructions. It is parsed with ``yaml.safe_load``, unknown keys are errors, and nothing
in a block is ever executed.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aegis.agents.context import FaultClass
from aegis.knowledge.chunking import Doc, load_corpus
from aegis.remediation import policy
from aegis.remediation.catalogue import ActionRejected, validate
from aegis.telemetry.catalogue import CATALOGUE as TEMPLATES

FENCE = re.compile(r"^```aegis-action[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
FAULT_CLASSES = frozenset(get_args(FaultClass))
MAX_STEPS = 10
# A syntactically valid placeholder: parameters are checked by the catalogue, not against a real workload.
_PROBE = {"namespace": "compile-check", "name": "compile-check"}


class StepSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    action: str
    when: list[str] | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    why: str = Field(min_length=10, max_length=600)
    verify: list[str] | None = None


@dataclass
class CompiledStep:
    runbook: str
    id: str
    order: int
    action: str
    params: dict[str, Any]
    when: list[str]
    services: list[str]
    why: str
    verify: list[str]
    tier: str
    required_role: str | None


@dataclass
class CompiledRunbook:
    id: str
    path: str
    title: str
    fault_classes: list[str]
    services: list[str]
    steps: list[CompiledStep] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return asdict(self) | {"ok": self.ok}


def _scope() -> tuple[list[str], list[str]]:
    from aegis.core.config import get_settings

    s = get_settings()
    return list(s.remediation_namespaces), list(s.remediation_services)


def compile_doc(doc: Doc) -> CompiledRunbook:
    """Compile one runbook. Errors make the whole runbook unusable for planning: a half-valid plan is not a plan."""
    out = CompiledRunbook(doc.id, doc.path, doc.title, list(doc.fault_classes), list(doc.services))
    namespaces, services = _scope()
    for fc in doc.fault_classes:
        if fc not in FAULT_CLASSES:
            out.errors.append(f"front matter: unknown fault class {fc!r}")
    out_of_scope = [s for s in doc.services if s not in services]
    if out_of_scope:
        out.notes.append(
            f"services outside the remediation scope (steps never apply to them): {', '.join(out_of_scope)}"
        )
    blocks = FENCE.findall(doc.body)
    if len(blocks) > MAX_STEPS:
        out.errors.append(f"{len(blocks)} aegis-action blocks; at most {MAX_STEPS} are allowed")
        return out
    seen: set[str] = set()
    for n, raw in enumerate(blocks, 1):
        where = f"block {n}"
        try:
            data = yaml.safe_load(raw)
            src = StepSource.model_validate(data)
        except yaml.YAMLError as e:
            out.errors.append(f"{where}: not valid YAML ({type(e).__name__})")
            continue
        except ValidationError as e:
            err = e.errors()[0]
            out.errors.append(f"{where}: {'.'.join(str(x) for x in err['loc']) or 'block'}: {err['msg']}")
            continue
        where = f"step {src.id!r}"
        if not _ID.fullmatch(src.id):
            out.errors.append(f"{where}: id must be lower-case letters, digits and dashes")
        if src.id in seen:
            out.errors.append(f"{where}: duplicate id")
        seen.add(src.id)
        try:
            spec, params = validate(src.action, _PROBE, src.params)
        except ActionRejected as e:
            out.errors.append(f"{where}: {e}")
            continue
        when = src.when if src.when is not None else list(doc.fault_classes)
        if not when:
            out.errors.append(f"{where}: addresses no fault class")
        for fc in when:
            if fc not in doc.fault_classes:
                out.errors.append(f"{where}: fault class {fc!r} is not one of the runbook's fault_classes")
        verify = src.verify if src.verify is not None else list(spec.fixes)
        for t in verify:
            if t not in TEMPLATES:
                out.errors.append(f"{where}: verify signal {t!r} is not an allowlisted telemetry template")
        if spec.name not in doc.actions:
            out.errors.append(f"{where}: {spec.name} is not listed in the front matter's actions")
        # The policy decides the gate, in dry run, for a service in scope. The tier comes from the catalogue.
        probe = next((s for s in doc.services if s in services), None)
        if probe is None or not namespaces:
            out.errors.append(f"{where}: none of the runbook's services is inside the remediation scope")
            continue
        d = policy.evaluate(
            {
                "action": spec.name,
                "target": {"namespace": namespaces[0], "name": probe},
                "allowed_namespaces": namespaces,
                "known_services": services,
                "dry_run": True,
            }
        )
        if not d.allow:
            out.errors.append(f"{where}: refused by policy: {'; '.join(d.reasons)}")
            continue
        out.steps.append(
            CompiledStep(
                runbook=doc.id,
                id=src.id,
                order=n,
                action=spec.name,
                params=params,
                when=when,
                services=[s for s in doc.services if s in services],
                why=src.why.strip(),
                verify=verify,
                tier=d.tier,
                required_role=d.required_role,
            )
        )
    listed_without_step = sorted(set(doc.actions) - {s.action for s in out.steps})
    if blocks and listed_without_step and not out.errors:
        out.notes.append(f"actions mentioned but with no typed step: {', '.join(listed_without_step)}")
    if out.errors:
        out.steps = []
    return out


def compile_corpus(root: str | Path) -> list[CompiledRunbook]:
    return [compile_doc(d) for d in load_corpus(root) if d.kind == "runbook"]


@lru_cache(maxsize=4)
def _cached(root: str, stamp: tuple[tuple[str, float], ...]) -> tuple[CompiledRunbook, ...]:
    return tuple(compile_corpus(root))


def compiled_runbooks(root: str | Path | None = None) -> list[CompiledRunbook]:
    """The compiled runbooks, recompiled when a file changes. An unreadable corpus compiles to nothing."""
    from aegis.core.config import get_settings

    r = Path(root or get_settings().knowledge_dir)
    try:
        stamp = tuple(sorted((str(p), p.stat().st_mtime) for p in r.rglob("*.md")))
    except OSError:
        return []
    return list(_cached(str(r.resolve()), stamp))


def plan_steps(fault_class: str, component: str, root: str | Path | None = None) -> list[CompiledStep]:
    """Typed steps for a root cause, best first, one per action.

    Runbooks whose *first* fault class is this one come first (the runbook written for this failure mode), then
    those that list it later. Within a runbook, the order the steps are written in is the order of preference."""
    ranked = sorted(
        (rb for rb in compiled_runbooks(root) if rb.ok and fault_class in rb.fault_classes),
        key=lambda rb: (rb.fault_classes.index(fault_class), rb.id),
    )
    out: list[CompiledStep] = []
    seen: set[str] = set()
    for rb in ranked:
        for st in rb.steps:
            if fault_class in st.when and component in st.services and st.action not in seen:
                seen.add(st.action)
                out.append(st)
    return out
