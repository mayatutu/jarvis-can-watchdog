"""Device recovery admission and results; no motor construction."""

import uuid
import time
from functools import wraps


def control_entry(rejection):
    """Reserve admission while legacy control handlers construct their processes."""
    def decorate(fn):
        @wraps(fn)
        def guarded(agent, *args, **kwargs):
            recovery = getattr(agent, "_device_recovery", None)
            if recovery is None:
                return fn(agent, *args, **kwargs)
            with agent._lock:
                if recovery.busy:
                    agent._emit(rejection, {"reason": "device_recovery_busy"})
                    return
                recovery.control_admissions += 1
            try:
                return fn(agent, *args, **kwargs)
            finally:
                with agent._lock:
                    recovery.control_admissions -= 1
        return guarded
    return decorate


class DeviceRecovery:
    def __init__(self, agent):
        self.agent = agent
        self.result = {}
        self.history = {}
        self.control_admissions = 0

    @property
    def busy(self):
        return self.result.get("status") in ("running", "blocked")

    def report(self):
        if self.result:
            self.agent._emit("device_recovery_result", dict(self.result))

    def accept(self, payload, *, local=False):
        agent = self.agent
        with agent._lock:
            request_id = str(payload.get("request_id") or "")
            if getattr(agent, "dry_run", False):
                return {"ok": False, "reason": "recovery_disabled_in_dry_run", "request_id": request_id}
            if not local and (payload.get("agent_instance_id") != agent._agent_instance_id
                              or payload.get("connection_epoch") != agent._connection_epoch):
                return {"ok": False, "reason": "stale_agent"}
            if request_id in self.history:
                previous = self.history[request_id]
                agent._emit("device_recovery_result", dict(previous))
                return {**previous, "ok": True}
            if (self.busy or self.control_admissions or agent._teleop_session_id or agent._home_running
                    or agent._arm_stack_running or agent._scene_setup_active
                    or getattr(agent, "_recovery_inflight", False) or agent._flow_busy()):
                return {"ok": False, "reason": "agent_busy", "request_id": request_id}
            self.result = {"request_id": request_id or uuid.uuid4().hex,
                           "status": "running", "ok": False, "devices": {}}
            self.history[self.result["request_id"]] = self.result
            agent.enqueue_teleop({"op": "device_recover", "request_id": self.result["request_id"],
                                 "deadline": time.monotonic() + 55})
            agent._emit("device_recovery_started", dict(self.result))
            return {"ok": True, "request_id": self.result["request_id"], "status": "running"}

    def execute(self, job):
        agent = self.agent
        deadline = job.get("deadline", time.monotonic() + 55)
        if job.get("request_id") != self.result.get("request_id"):
            return
        cleanup_verified = False
        try:
            if time.monotonic() >= deadline:
                result = {"ok": False, "cleanup_verified": True, "detail": "Recovery expired in queue; no action taken"}
            elif not agent._verify_local_stop(generation=agent._teleop_generation):
                result = {"ok": False, "cleanup_verified": False, "detail": "owned process cleanup failed"}
            else:
                from yam_deploy.recovery import recover_devices, RecoveryRejected
                try:
                    result = recover_devices(deadline=deadline)
                except RecoveryRejected as exc:
                    result = {"ok": False, "cleanup_verified": True, "detail": str(exc)}
        except Exception as exc:
            result = {"ok": False, "cleanup_verified": cleanup_verified, "detail": str(exc)}
        with agent._lock:
            self.result.update(result)
            self.result["status"] = ("blocked" if not result.get("cleanup_verified")
                                     else "succeeded" if result.get("ok") else "failed")
        self.report()
