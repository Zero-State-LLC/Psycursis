"""Coordinator mixin for ADR-0007 reflex policy, Starlark cartridges, and auto-distillation.

Zero external runtime dependencies and zero `Any`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .reflex_vm import ExecutionMode, FuelBudget, InMemoryStarlarkHost, ReflexVmError, StarlarkVm
from .shadow_learn import AutoDistillEngine, AutoDistillPolicy


class CoordinatorReflexMixin:
    """Adds ADR-0007 execution mode, conformal alpha, grounder mode, and S0 cartridge management."""

    _reflex_ready: bool = False
    execution_mode: ExecutionMode = "governed"
    conformal_alpha: float = 0.05
    grounder_mode: str = "auto"
    auto_distill: AutoDistillEngine

    def _init_reflex_state(self) -> None:
        self.execution_mode = "governed"
        self.conformal_alpha = 0.05
        self.grounder_mode = "auto"
        self.auto_distill = AutoDistillEngine(AutoDistillPolicy())
        self._reflex_ready = True

    def _ensure_reflex(self) -> None:
        if not getattr(self, "_reflex_ready", False):
            self._init_reflex_state()

    def set_reflex_policy(
        self,
        *,
        execution_mode: str | None = None,
        conformal_alpha: float | None = None,
        grounder_mode: str | None = None,
    ) -> dict[str, object]:
        """Update coordinator-level reflex mode, conformal miscoverage alpha, or grounder."""
        self._ensure_reflex()
        if execution_mode is not None:
            mode = str(execution_mode).lower()
            if mode not in {"fast", "governed"}:
                raise ValueError(f"Unsupported execution_mode {execution_mode!r}; expected fast|governed")
            self.execution_mode = "fast" if mode == "fast" else "governed"
        if conformal_alpha is not None:
            alpha = float(conformal_alpha)
            if not (0.01 <= alpha <= 0.50):
                raise ValueError("conformal_alpha must be within [0.01, 0.50]")
            self.conformal_alpha = alpha
        if grounder_mode is not None:
            gm = str(grounder_mode).lower()
            if gm not in {"auto", "llamacpp", "onnx_gui_actor", "jev"}:
                raise ValueError(f"Unsupported grounder {grounder_mode!r}")
            self.grounder_mode = gm
        return {
            "execution_mode": self.execution_mode,
            "conformal_alpha": self.conformal_alpha,
            "grounder": self.grounder_mode,
        }

    def register_cartridge(
        self,
        cartridge_id: str,
        source: str,
        *,
        params: Sequence[str] = (),
        baseline_roi_dhash: Sequence[int] = (),
    ) -> dict[str, object]:
        """Register a compiled Starlark-Core cartridge after static safety validation."""
        self._ensure_reflex()
        cart = self.auto_distill.register_cartridge(
            cartridge_id,
            source,
            params=params,
            baseline_roi_dhash=baseline_roi_dhash,
        )
        return {"ok": True, "cartridge": cart.to_dict()}

    def list_cartridges(self) -> dict[str, object]:
        self._ensure_reflex()
        items = self.auto_distill.list_cartridges()
        return {"ok": True, "count": len(items), "cartridges": items}

    def cartridge_stats(self) -> dict[str, object]:
        self._ensure_reflex()
        return {"ok": True, **self.auto_distill.stats()}

    def run_reflex_conformance(self) -> dict[str, object]:
        """Run a lightweight deterministic self-check against the Starlark-Core VM."""
        self._ensure_reflex()
        vm = StarlarkVm(host=InMemoryStarlarkHost(), execution_mode=self.execution_mode)
        checks: list[dict[str, object]] = []
        ok_res = vm.run('def add(a, b):\n    return a + b\nadd(2, 3)\n', budget=FuelBudget(max_instructions=1000))
        checks.append({"name": "arith_def", "passed": ok_res.value == 5})
        rec_blocked = False
        try:
            vm.run("def f(n):\n    return f(n)\nf(1)\n")
        except ReflexVmError as exc:
            rec_blocked = exc.code == "recursion_error"
        checks.append({"name": "recursion_rejected", "passed": rec_blocked})
        while_blocked = False
        try:
            vm.run("while True:\n    pass\n")
        except ReflexVmError as exc:
            while_blocked = exc.code == "security_error"
        checks.append({"name": "while_rejected", "passed": while_blocked})
        all_ok = all(bool(c["passed"]) for c in checks)
        return {"ok": all_ok, "checks": checks, "execution_mode": self.execution_mode}

    def run_surface_conformance_check(self) -> dict[str, object]:
        """Run cross-OS DesktopSurface replay conformance and live adapter probes."""
        from .backends.universal_surface import run_surface_conformance

        return run_surface_conformance()

    def replay_s0_cartridge(
        self,
        cartridge_id: str,
        *,
        params: Mapping[str, object] | None = None,
        curr_rgb: bytes | None = None,
        width: int = 0,
        height: int = 0,
    ) -> dict[str, object]:
        """Replay a registered or auto-distilled S0 cartridge against the in-memory host."""
        self._ensure_reflex()
        return self.auto_distill.check_and_replay_s0(
            cartridge_id,
            InMemoryStarlarkHost(),
            params=params,
            curr_rgb=curr_rgb,
            width=width,
            height=height,
            execution_mode=self.execution_mode,
        )
