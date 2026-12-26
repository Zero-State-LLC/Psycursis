"""Unix-socket HTTP clients for Firecracker and Cloud Hypervisor microVMs (zero deps, zero Any)."""

from __future__ import annotations

import http.client
import json
import socket
from collections.abc import Callable, Mapping
from dataclasses import dataclass

_MAX_RESPONSE_BYTES = 1_048_576


@dataclass(frozen=True)
class ApiResponse:
    """Minimal HTTP response returned by a microVM control socket."""

    status: int
    body: str = ""


ApiRequestFn = Callable[[str, str, dict[str, object] | None], ApiResponse]


class _UnixHTTPConnection(http.client.HTTPConnection):
    """Stdlib ``HTTPConnection`` speaking HTTP/1.1 over an ``AF_UNIX`` socket."""

    def __init__(self, socket_path: str, timeout: float = 5.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        af_unix = getattr(socket, "AF_UNIX", None)
        if af_unix is None:
            raise OSError("AF_UNIX sockets are not supported on this platform")
        sock = socket.socket(af_unix, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            sock.connect(self._socket_path)
        except OSError:
            sock.close()
            raise
        self.sock = sock


class UnixSocketHttpClient:
    """HTTP-over-Unix-socket JSON client with injectable transport for cross-OS tests."""

    def __init__(
        self,
        socket_path: str,
        *,
        timeout: float = 5.0,
        transport: ApiRequestFn | None = None,
    ) -> None:
        self.socket_path = socket_path
        self._timeout = timeout
        self._transport = transport

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, object] | None = None,
    ) -> ApiResponse:
        if self._transport is not None:
            resp = self._transport(method, path, payload)
        else:
            conn = _UnixHTTPConnection(self.socket_path, timeout=self._timeout)
            try:
                body_bytes = (
                    json.dumps(payload, separators=(",", ":")).encode("utf-8")
                    if payload is not None
                    else None
                )
                headers = {"Accept": "application/json"}
                if body_bytes is not None:
                    headers["Content-Type"] = "application/json"
                    headers["Content-Length"] = str(len(body_bytes))
                conn.request(method, path, body=body_bytes, headers=headers)
                http_resp = conn.getresponse()
                raw_body = http_resp.read(_MAX_RESPONSE_BYTES + 1)
                if len(raw_body) > _MAX_RESPONSE_BYTES:
                    raise RuntimeError(
                        f"MicroVM API {method} {path} response exceeded {_MAX_RESPONSE_BYTES} bytes"
                    )
                resp = ApiResponse(
                    status=int(http_resp.status),
                    body=raw_body.decode("utf-8", errors="replace"),
                )
            finally:
                conn.close()
        if resp.status >= 400:
            raise RuntimeError(
                f"MicroVM API {method} {path} failed ({resp.status}): {resp.body.strip()}"
            )
        return resp


class FirecrackerApiClient:
    """Client for Firecracker's official HTTP-over-Unix-socket control API."""

    def __init__(
        self,
        socket_path: str,
        *,
        timeout: float = 5.0,
        transport: ApiRequestFn | None = None,
    ) -> None:
        self._http = UnixSocketHttpClient(socket_path, timeout=timeout, transport=transport)

    @property
    def socket_path(self) -> str:
        return self._http.socket_path

    def configure_and_start(
        self,
        kernel_image_path: str,
        rootfs_path: str,
        *,
        vcpu_count: int = 2,
        mem_size_mib: int = 1024,
        boot_args: str = "console=ttyS0 reboot=k panic=1 pci=off",
        vsock_guest_cid: int | None = 3,
        vsock_uds_path: str | None = None,
    ) -> list[ApiResponse]:
        responses = [
            self._http.request(
                "PUT",
                "/boot-source",
                {"kernel_image_path": kernel_image_path, "boot_args": boot_args},
            ),
            self._http.request(
                "PUT",
                "/drives/rootfs",
                {
                    "drive_id": "rootfs",
                    "path_on_host": rootfs_path,
                    "is_root_device": True,
                    "is_read_only": False,
                },
            ),
            self._http.request(
                "PUT",
                "/machine-config",
                {
                    "vcpu_count": int(vcpu_count),
                    "mem_size_mib": int(mem_size_mib),
                    "track_dirty_pages": True,
                },
            ),
        ]
        if vsock_guest_cid is not None and vsock_uds_path:
            responses.append(
                self._http.request(
                    "PUT",
                    "/vsock",
                    {"guest_cid": int(vsock_guest_cid), "uds_path": vsock_uds_path},
                )
            )
        responses.append(
            self._http.request("PUT", "/actions", {"action_type": "InstanceStart"})
        )
        return responses

    def create_snapshot(
        self,
        snapshot_path: str,
        mem_file_path: str,
        *,
        diff: bool = False,
    ) -> list[ApiResponse]:
        responses = [self._http.request("PATCH", "/vm", {"state": "Paused"})]
        snap_err: BaseException | None = None
        try:
            responses.append(
                self._http.request(
                    "PUT",
                    "/snapshot/create",
                    {
                        "snapshot_type": "Diff" if diff else "Full",
                        "snapshot_path": snapshot_path,
                        "mem_file_path": mem_file_path,
                    },
                )
            )
        except BaseException as exc:
            snap_err = exc
            raise
        finally:
            try:
                resumed = self._http.request("PATCH", "/vm", {"state": "Resumed"})
                if snap_err is None:
                    responses.append(resumed)
            except Exception:
                if snap_err is None:
                    raise
        return responses

    def load_snapshot(
        self,
        snapshot_path: str,
        mem_file_path: str,
        *,
        enable_diff: bool = True,
        resume: bool = True,
    ) -> ApiResponse:
        return self._http.request(
            "PUT",
            "/snapshot/load",
            {
                "snapshot_path": snapshot_path,
                "mem_file_path": mem_file_path,
                "enable_diff_snapshots": bool(enable_diff),
                "resume_vm": bool(resume),
            },
        )

    def shutdown(self) -> ApiResponse:
        return self._http.request("PUT", "/actions", {"action_type": "SendCtrlAltDel"})


class CloudHypervisorApiClient:
    """Client for Cloud Hypervisor's official ``/api/v1/vm.*`` Unix-socket API."""

    def __init__(
        self,
        socket_path: str,
        *,
        timeout: float = 5.0,
        transport: ApiRequestFn | None = None,
    ) -> None:
        self._http = UnixSocketHttpClient(socket_path, timeout=timeout, transport=transport)

    @property
    def socket_path(self) -> str:
        return self._http.socket_path

    def create_and_boot(
        self,
        vm_config: Mapping[str, object],
    ) -> list[ApiResponse]:
        return [
            self._http.request("PUT", "/api/v1/vm.create", dict(vm_config)),
            self._http.request("PUT", "/api/v1/vm.boot", None),
        ]

    def create_snapshot(self, destination_url: str) -> list[ApiResponse]:
        responses = [self._http.request("PUT", "/api/v1/vm.pause", None)]
        snap_err: BaseException | None = None
        try:
            responses.append(
                self._http.request(
                    "PUT",
                    "/api/v1/vm.snapshot",
                    {"destination_url": destination_url},
                )
            )
        except BaseException as exc:
            snap_err = exc
            raise
        finally:
            try:
                resumed = self._http.request("PUT", "/api/v1/vm.resume", None)
                if snap_err is None:
                    responses.append(resumed)
            except Exception:
                if snap_err is None:
                    raise
        return responses

    def restore_snapshot(self, source_url: str) -> list[ApiResponse]:
        return [
            self._http.request("PUT", "/api/v1/vm.restore", {"source_url": source_url}),
            self._http.request("PUT", "/api/v1/vm.resume", None),
        ]

    def shutdown(self) -> ApiResponse:
        return self._http.request("PUT", "/api/v1/vm.shutdown", None)


__all__ = [
    "ApiRequestFn",
    "ApiResponse",
    "CloudHypervisorApiClient",
    "FirecrackerApiClient",
    "UnixSocketHttpClient",
]
