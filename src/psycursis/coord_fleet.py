"""Fleet management, authenticated mesh dispatch, and wormhole teleportation mixin."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from .fleet import plan_fleet_allocation
from .models import TargetWindow
from .windows import compute_facing_portal_points, window_jet_velocity
from .wormhole import (
    DEFAULT_MAX_FILE_BYTES,
    encode_file_artifact,
    materialize_file_artifact,
)

logger = logging.getLogger(__name__)


class CoordinatorFleetMixin:
    """Wormhole teleportation, FleetMesh dispatch, and multi-browser fleet control."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    async def portal_teleport(
        self,
        source_cursor_id: str,
        dest_cursor_id: str,
        key: str,
        value: object = None,
        payload_type: str = "auto",
        channel: str | None = None,
        dest_node: str | None = None,
        pull_channel: bool = False,
        extract_mode: str | None = None,
        paste_dest: bool = False,
        dest_ref: str | None = None,
        source_path: str | None = None,
        dest_filename: str | None = None,
        dest_dir: str | None = None,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        upload_dest_ref: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Open a wormhole between cursors, windows, or fleet nodes and teleport typed payloads."""
        src = self._resolve_slot(source_cursor_id)
        dst = self._resolve_slot(dest_cursor_id)
        resolved = self._resolve_target(target)
        src_cdp = self._cdp_for_cursor(src, resolved)
        dst_cdp = self._cdp_for_cursor(dst, resolved)
        ch_id = str(channel or f"{src.cursor_id}->{dest_node or dst.cursor_id}")
        ptype = str(payload_type or "auto").lower()

        if pull_channel:
            pulled = self.wormholes.pull(ch_id, consumer=dst.cursor_id, limit=1)
            payload_val = pulled[0]["value"] if pulled else value
            if pulled and ptype == "auto":
                ptype = str(pulled[0].get("payload_type") or "auto")
        else:
            payload_val = value

        if source_path is not None:
            ptype = "file"
            payload_val = encode_file_artifact(
                source_path,
                dest_filename=dest_filename,
                max_bytes=int(max_file_bytes),
            )
        elif ptype == "session" and payload_val is None and src_cdp is not None:
            payload_val = await src_cdp.export_session_state()
        elif payload_val is None and extract_mode:
            extracted = await self.cdp_extract(cursor_id=src.cursor_id, mode=extract_mode, max_chars=400)
            payload_val = extracted.get("text") if isinstance(extracted, dict) else extracted

        wh_pkt = self.wormholes.push(
            ch_id, key, payload_val, payload_type=ptype,
            source=src.cursor_id, dest=dst.cursor_id, dest_node=dest_node,
        )
        ptype = str(wh_pkt["payload_type"])
        entry = self.blackboard.publish(key, wh_pkt["preview"], publisher=src.cursor_id)

        # Compute edge-facing portal points when source & dest live in separate OS windows.
        sx, sy = float(src.x or 180.0), float(src.y or 180.0)
        dx, dy = float(dst.x or 600.0), float(dst.y or 300.0)
        jet_x, jet_y = dx - sx, dy - sy
        sm = self.cdp_pool.window_meta_for_cursor(src.cursor_id)
        dm = self.cdp_pool.window_meta_for_cursor(dst.cursor_id)
        if (
            sm.get("bounds")
            and dm.get("bounds")
            and sm.get("window_id") != dm.get("window_id")
            and not dest_node
        ):
            (sx, sy), (dx, dy) = compute_facing_portal_points(sm["bounds"], dm["bounds"])
            # Each point is local to its own window, so their difference is not a direction.
            jet_x, jet_y = window_jet_velocity(sm["bounds"], dm["bounds"])

        wh_stats = self.wormholes.stats(active_cursors=len(self.slots))
        if src_cdp is not None:
            try:
                await src_cdp.open_portal(sx, sy, "out", f"OUT:{key}", "#a78bfa")
                await src_cdp.set_wormhole_nexus(
                    True, sx, sy, {"label": f"WH:{ch_id}", "packets": wh_stats["packets_transferred"], "links": wh_stats["active_links"]}
                )
                src_cdp.send_visual_signal(
                    src,
                    {"ink_pulse": {"x": sx, "y": sy, "vx": jet_x, "vy": jet_y, "color": "#a78bfa", "radius": 0.06, "stress": 0.0}},
                )
            except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                logger.debug("Source portal visual failed for %s: %s", src.cursor_id, exc)

        relay_result: dict[str, object] | None = None
        session_imported: dict[str, object] | None = None
        file_materialized: dict[str, object] | None = None
        pasted = False
        paste_res: dict[str, object] | None = None

        if dest_node:
            relay_result = await self.mesh.relay_wormhole(
                dest_node=str(dest_node), key=str(key), value=payload_val, payload_type=ptype,
                source_cursor_id=src.cursor_id, dest_cursor_id=dst.cursor_id,
                channel=ch_id, paste_dest=paste_dest, dest_ref=dest_ref,
                dest_filename=dest_filename, dest_dir=dest_dir,
                max_file_bytes=int(max_file_bytes) if ptype == "file" else None,
            )
        else:
            if dst_cdp is not None:
                try:
                    await dst_cdp.open_portal(dx, dy, "in", f"IN:{key}", "#22d3ee")
                    dst_cdp.send_visual_signal(
                        dst,
                        {"ink_pulse": {"x": dx, "y": dy, "vx": -jet_x, "vy": -jet_y, "color": "#22d3ee", "radius": 0.06, "stress": 0.0}},
                    )
                    if src_cdp is dst_cdp:
                        await dst_cdp.wormhole_pulse(sx, sy, dx, dy, label=f"WH:{key}", color="#a78bfa")
                except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    logger.debug("Dest portal visual failed for %s: %s", dst.cursor_id, exc)
            if ptype == "file" and isinstance(payload_val, dict):
                file_materialized = materialize_file_artifact(
                    payload_val,
                    dest_dir=dest_dir,
                    dest_filename=dest_filename,
                    max_bytes=int(max_file_bytes),
                )
                if upload_dest_ref and dst_cdp is not None:
                    paste_res = await self.cdp_upload_files(
                        ref=upload_dest_ref,
                        files=[file_materialized["path"]],
                        cursor_id=dst.cursor_id,
                    )
                    pasted = True
            elif ptype == "session" and isinstance(payload_val, dict) and dst_cdp is not None:
                session_imported = await dst_cdp.import_session_state(payload_val)
            elif ptype == "form_map" and paste_dest and isinstance(payload_val, dict):
                fields = [
                    {"cursor_id": dst.cursor_id, "ref": str(k), "value": str(v)}
                    for k, v in payload_val.items()
                ]
                paste_res = await self.fill_form_parallel(fields, target=resolved)
                pasted = True
            elif paste_dest:
                paste_res = await self.type_text(
                    dst.cursor_id, text=str(payload_val if payload_val is not None else entry["value"]),
                    ref=dest_ref, target=resolved,
                )
                pasted = True

        outcome = {
            "teleported": True,
            "key": str(key),
            "channel": ch_id,
            "payload_type": ptype,
            "source_cursor_id": src.cursor_id,
            "dest_cursor_id": dst.cursor_id,
            "dest_node": dest_node,
            "value": wh_pkt["preview"],
            "bytes": wh_pkt["bytes"],
            "session_imported": session_imported,
            "file_materialized": file_materialized,
            "relay_result": relay_result,
            "pasted": pasted,
            "paste_result": paste_res,
            "wormhole_stats": wh_stats,
        }
        self.tracer.record("portal_teleport", outcome)
        self.event_bus.publish(
            "portal_teleport",
            {"key": str(key), "channel": ch_id, "payload_type": ptype, "dest_node": dest_node,
             "source_cursor_id": src.cursor_id, "dest_cursor_id": dst.cursor_id},
        )
        return outcome

    async def mesh_dispatch(
        self,
        action: str,
        name: str | None = None,
        url: str | None = None,
        auth_token: str | None = None,
        weight: int = 1,
        max_browsers: int = 10,
        tags: list[str] | None = None,
        strategy: str = "capacity",
        retry_failover: bool = True,
        required_tag: str | None = None,
        tool_name: str | None = None,
        calls: list[dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """Manage or fan out authenticated capacity-weighted calls across FleetMesh."""
        if action == "register":
            if not name or not url:
                raise ValueError("mesh_dispatch register requires 'name' and 'url'")
            node = self.mesh.register_node(
                name, url, weight=weight, auth_token=auth_token,
                max_browsers=max_browsers, tags=tags,
            )
            return {"registered": True, "node": node}
        if action == "remove":
            if not name:
                raise ValueError("mesh_dispatch remove requires 'name'")
            return {"removed": self.mesh.remove_node(name), "name": name}
        if action == "list":
            nodes = self.mesh.list_nodes()
            return {"count": len(nodes), "nodes": nodes}
        if action == "health":
            return await self.mesh.health_check()
        if action == "dispatch":
            if not tool_name:
                raise ValueError("mesh_dispatch dispatch requires 'tool_name'")
            return await self.mesh.dispatch_tool(
                tool_name, arguments_list=calls, strategy=strategy,
                retry_failover=retry_failover, required_tag=required_tag,
            )
        raise ValueError(f"Unsupported mesh_dispatch action: {action!r}")

    async def fleet_manage(
        self,
        action: str = "status",
        count: int | None = None,
        isolation: str = "context",
        contexts_per_browser: int = 5,
        headless: bool = True,
        base_url: str = "about:blank",
        name: str | None = None,
        url: str | None = None,
        auth_token: str | None = None,
        weight: int = 1,
        max_browsers: int = 10,
        tags: list[str] | None = None,
        tool_name: str | None = None,
        calls: list[dict[str, object]] | None = None,
        urls: list[str] | None = None,
        strategy: str = "capacity",
        retry_failover: bool = True,
        extra: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Provision, scale, health-check, and fan out across 20-30+ browsers on 1..N machines."""
        act = str(action or "status").strip().lower()
        if act.startswith("seat_"):
            return self.handle_seat_action(act, extra or {"name": name, "url": url})
        if act.startswith("colleague_"):
            return self.handle_colleague_action(act, extra or {"name": name, "url": url})
        if act == "status":
            return {
                "local_fleet": self.local_fleet.status(),
                "nodes": self.mesh.list_nodes(),
                "wormholes": self.wormholes.stats(active_cursors=len(self.slots)),
            }
        if act == "spawn_local":
            return await self.local_fleet.spawn(
                count=int(count or 4), isolation=isolation,
                contexts_per_browser=int(contexts_per_browser),
                headless=bool(headless), base_url=base_url,
            )
        if act == "scale_local":
            return await self.local_fleet.scale(
                count=int(count if count is not None else 0), isolation=isolation,
                contexts_per_browser=int(contexts_per_browser),
                headless=bool(headless), base_url=base_url,
            )
        if act == "shutdown_local":
            return await self.local_fleet.shutdown_all()
        if act == "heal":
            return await self.local_fleet.check_and_heal(
                headless=headless,
                base_url=base_url,
            )
        if act == "register_node":
            if not name or not url:
                raise ValueError("fleet_manage register_node requires 'name' and 'url'")
            node = self.mesh.register_node(
                name, url, weight=weight, auth_token=auth_token,
                max_browsers=max_browsers, tags=tags,
            )
            return {"registered": True, "node": node}
        if act == "remove_node":
            if not name:
                raise ValueError("fleet_manage remove_node requires 'name'")
            return {"removed": self.mesh.remove_node(name), "name": name}
        if act == "health":
            return await self.mesh.health_check()
        if act == "provision_fleet":
            nodes = self.mesh.list_nodes()
            total = max(1, int(count or 20))
            if not nodes:
                return await self.local_fleet.spawn(
                    count=total, isolation=isolation,
                    contexts_per_browser=int(contexts_per_browser),
                    headless=bool(headless), base_url=base_url,
                )
            healthy_nodes = [n for n in nodes if n.get("healthy", True)] or nodes
            alloc = plan_fleet_allocation(total, healthy_nodes)
            targets = [(n["name"], alloc[n["name"]]) for n in healthy_nodes if alloc.get(n["name"], 0) > 0]
            import asyncio as _aio

            per_node = list(
                await _aio.gather(
                    *(
                        self.mesh.dispatch_to_node(
                            nname,
                            "fleet_manage",
                            {
                                "action": "spawn_local",
                                "count": ncount,
                                "isolation": isolation,
                                "contexts_per_browser": int(contexts_per_browser),
                                "headless": bool(headless),
                                "base_url": base_url,
                            },
                        )
                        for nname, ncount in targets
                    )
                )
            )
            errors = sum(1 for r in per_node if not r.get("ok"))
            dispatch_res = {
                "nodes_queried": len(targets),
                "total_dispatched": len(per_node),
                "strategy": "targeted",
                "failovers": 0,
                "errors": errors,
                "results": per_node,
            }
            return {"requested_browsers": total, "allocation": alloc, "dispatch": dispatch_res}
        if act == "fanout":
            tname = tool_name or ("cdp_navigate" if urls else "pool_status")
            arg_list: list[dict[str, object]] = (
                calls if calls is not None else ([{"url": u} for u in urls] if urls else [{}])
            )
            return await self.mesh.dispatch_tool(
                tname, arguments_list=arg_list, strategy=strategy, retry_failover=retry_failover
            )
        raise ValueError(f"Unsupported fleet_manage action: {action!r}")
