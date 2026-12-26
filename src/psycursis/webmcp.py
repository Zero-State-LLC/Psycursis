"""W3C WebMCP multi-cursor bridge: bootstrap observer, discovery, invocation, and policy gating."""

from __future__ import annotations

import json
import re
from typing import Protocol

from .jev import _DESTRUCTIVE_RE
from .policy import SecurityPolicy, enforce_destructive_policy, redact_sensitive_data

_SEP_RE = re.compile(r"[_\-./:]+")
_ACRONYM_RE = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_DEFAULT_MAX_DESCRIPTION = 500
_DEFAULT_MAX_NAME = 160

__all__ = [
    "WEBMCP_BOOTSTRAP_JS",
    "WEBMCP_DISCOVER_JS",
    "build_webmcp_call_js",
    "call_webmcp_tool",
    "discover_webmcp_tools",
    "format_webmcp_catalog",
]

# Safe, idempotent document-start script that observes imperative WebMCP tool
# registrations on navigator.modelContext without breaking pages that do not use it.
WEBMCP_BOOTSTRAP_JS: str = r"""(() => {
  try {
    if (window.__psyWebMcp && window.__psyWebMcp.__installed) {
      if (typeof navigator !== "undefined" && navigator.modelContext) {
        window.__psyWebMcp.attach(navigator.modelContext);
      }
      return;
    }

    const tools = new Map();
    const contextNames = new Set();
    const wrappedObjects = typeof WeakSet === "function" ? new WeakSet() : null;

    const trunc = (val, limit) =>
      String(val == null ? "" : val)
        .replace(/\s+/g, " ")
        .trim()
        .slice(0, limit);

    const cloneSchema = (schema) => {
      if (!schema || typeof schema !== "object") {
        return { type: "object", properties: {}, required: [] };
      }
      try {
        const cloned = JSON.parse(JSON.stringify(schema));
        if (!cloned || typeof cloned !== "object") {
          return { type: "object", properties: {}, required: [] };
        }
        return cloned;
      } catch (_) {
        return { type: "object", properties: {}, required: [] };
      }
    };

    const normalizeEntry = (tool) => {
      if (!tool || typeof tool !== "object") return null;
      const name = trunc(tool.name, 160);
      if (!name) return null;
      const rawName = String(tool.name == null ? "" : tool.name).slice(0, 4096);
      const rawDescription = String(tool.description == null ? "" : tool.description).slice(0, 65536);
      return {
        name,
        rawName,
        description: trunc(tool.description, 500),
        rawDescription,
        inputSchema: cloneSchema(tool.inputSchema || tool.parameters),
        annotations:
          tool.annotations && typeof tool.annotations === "object"
            ? (() => {
                try {
                  return JSON.parse(JSON.stringify(tool.annotations));
                } catch (_) {
                  return {};
                }
              })()
            : {},
        execute: typeof tool.execute === "function" ? tool.execute : null,
      };
    };

    const register = (tool) => {
      const entry = normalizeEntry(tool);
      if (!entry) return false;
      tools.set(entry.name, entry);
      contextNames.delete(entry.name);
      return true;
    };

    const unregister = (nameOrTool) => {
      const name = trunc(
        nameOrTool && typeof nameOrTool === "object" ? nameOrTool.name : nameOrTool,
        160
      );
      if (!name) return false;
      contextNames.delete(name);
      return tools.delete(name);
    };

    const replaceContext = (ctx) => {
      for (const prev of contextNames) {
        tools.delete(prev);
      }
      contextNames.clear();
      const list = ctx && Array.isArray(ctx.tools) ? ctx.tools : [];
      for (const tool of list) {
        const entry = normalizeEntry(tool);
        if (entry) {
          tools.set(entry.name, entry);
          contextNames.add(entry.name);
        }
      }
    };

    const clearContext = () => {
      for (const prev of contextNames) {
        tools.delete(prev);
      }
      contextNames.clear();
    };

    const list = () => {
      const out = [];
      for (const entry of tools.values()) {
        out.push({
          name: entry.name,
          description: entry.description,
          kind: "imperative",
          inputSchema: cloneSchema(entry.inputSchema),
          hasExecute: typeof entry.execute === "function",
          readOnly: Boolean(entry.annotations && entry.annotations.readOnlyHint),
        });
      }
      return out;
    };

    const get = (name) => tools.get(trunc(name, 160)) || null;

    const wrapMethod = (target, methodName, afterCall) => {
      try {
        const orig = target[methodName];
        if (typeof orig !== "function") return;
        const wrapped = function (...args) {
          const result = orig.apply(this, args);
          try {
            afterCall(args);
          } catch (_) {
            // Never disrupt page behavior.
          }
          return result;
        };
        try {
          Object.defineProperty(wrapped, "__psyWebMcpWrapped", { value: true });
        } catch (_) {}
        target[methodName] = wrapped;
      } catch (_) {
        // Frozen or non-writable modelContext objects are ignored safely.
      }
    };

    const attach = (mc) => {
      if (!mc || (typeof mc !== "object" && typeof mc !== "function")) return;
      if (wrappedObjects) {
        if (wrappedObjects.has(mc)) return;
        wrappedObjects.add(mc);
      } else if (mc.__psyWebMcpAttached) {
        return;
      } else {
        try {
          Object.defineProperty(mc, "__psyWebMcpAttached", { value: true });
        } catch (_) {}
      }

      if (typeof mc.registerTool === "function") {
        wrapMethod(mc, "registerTool", (args) => {
          register(args[0]);
        });
      }
      if (typeof mc.unregisterTool === "function") {
        wrapMethod(mc, "unregisterTool", (args) => {
          unregister(args[0]);
        });
      }
      if (typeof mc.provideContext === "function") {
        wrapMethod(mc, "provideContext", (args) => {
          replaceContext(args[0]);
        });
      }
      if (typeof mc.clearContext === "function") {
        wrapMethod(mc, "clearContext", () => {
          clearContext();
        });
      }
    };

    const registry = {
      __installed: true,
      register,
      unregister,
      replaceContext,
      clearContext,
      list,
      get,
      attach,
    };

    try {
      Object.defineProperty(window, "__psyWebMcp", {
        value: registry,
        configurable: true,
        enumerable: false,
        writable: false,
      });
    } catch (_) {
      window.__psyWebMcp = registry;
    }

    if (typeof navigator !== "undefined" && navigator !== null) {
      const existing = (() => {
        try {
          return navigator.modelContext;
        } catch (_) {
          return undefined;
        }
      })();

      if (existing) {
        attach(existing);
      }

      try {
        const ownDesc = Object.getOwnPropertyDescriptor(navigator, "modelContext");
        const proto = Object.getPrototypeOf(navigator);
        const protoDesc = proto ? Object.getOwnPropertyDescriptor(proto, "modelContext") : undefined;
        const canDefineOwn =
          (!ownDesc || ownDesc.configurable !== false) &&
          (!existing || (ownDesc && !ownDesc.get));

        if (canDefineOwn && (!protoDesc || protoDesc.configurable !== false || protoDesc.set)) {
          let current = existing;
          Object.defineProperty(navigator, "modelContext", {
            configurable: true,
            enumerable: true,
            get() {
              if (current) {
                attach(current);
                return current;
              }
              if (protoDesc && typeof protoDesc.get === "function") {
                try {
                  const nativeVal = protoDesc.get.call(this);
                  if (nativeVal) attach(nativeVal);
                  return nativeVal;
                } catch (_) {
                  return undefined;
                }
              }
              return undefined;
            },
            set(val) {
              current = val;
              if (val) attach(val);
              if (protoDesc && typeof protoDesc.set === "function") {
                try {
                  protoDesc.set.call(this, val);
                } catch (_) {}
              }
            },
          });
        }
      } catch (_) {
        // Strict environments or non-configurable navigator descriptors are tolerated.
      }
    }
  } catch (_) {
    // Bootstrap must never break page execution.
  }
})();"""

# Evaluates inside a page and returns imperative + declarative WebMCP tools.
WEBMCP_DISCOVER_JS: str = r"""(() => {
  const trunc = (val, limit) =>
    String(val == null ? "" : val)
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, limit);

  const cloneSchema = (schema) => {
    if (!schema || typeof schema !== "object") {
      return { type: "object", properties: {}, required: [] };
    }
    try {
      const cloned = JSON.parse(JSON.stringify(schema));
      if (!cloned || typeof cloned !== "object") {
        return { type: "object", properties: {}, required: [] };
      }
      if (!cloned.type) cloned.type = "object";
      if (!cloned.properties || typeof cloned.properties !== "object") cloned.properties = {};
      if (!Array.isArray(cloned.required)) cloned.required = [];
      return cloned;
    } catch (_) {
      return { type: "object", properties: {}, required: [] };
    }
  };

  const tools = [];
  const seen = new Set();
  let imperativeCount = 0;
  let declarativeCount = 0;

  const pushTool = (tool) => {
    const name = trunc(tool && tool.name, 160);
    if (!name || seen.has(name)) return;
    seen.add(name);
    tools.push(tool);
    if (tool.kind === "imperative") imperativeCount += 1;
    else if (tool.kind === "declarative") declarativeCount += 1;
  };

  try {
    const reg = window.__psyWebMcp;
    const mc = typeof navigator !== "undefined" ? navigator.modelContext : undefined;
    if (reg && typeof reg.attach === "function" && mc) {
      reg.attach(mc);
    }
    if (reg && typeof reg.list === "function") {
      const captured = reg.list();
      if (Array.isArray(captured)) {
        for (const item of captured) {
          if (!item || !item.name) continue;
          pushTool({
            name: trunc(item.name, 160),
            description: trunc(item.description, 500),
            kind: "imperative",
            inputSchema: cloneSchema(item.inputSchema),
            readOnly: Boolean(item.readOnly),
          });
        }
      }
    }

    if (mc && typeof mc === "object") {
      let nativeList = null;
      if (typeof mc.getTools === "function") {
        try {
          nativeList = mc.getTools();
        } catch (_) {}
      } else if (typeof mc.listTools === "function") {
        try {
          nativeList = mc.listTools();
        } catch (_) {}
      } else if (Array.isArray(mc.tools)) {
        nativeList = mc.tools;
      } else if (mc.tools && typeof mc.tools.values === "function") {
        try {
          nativeList = Array.from(mc.tools.values());
        } catch (_) {}
      }
      if (Array.isArray(nativeList)) {
        for (const item of nativeList) {
          if (!item || typeof item !== "object" || !item.name) continue;
          pushTool({
            name: trunc(item.name, 160),
            description: trunc(item.description, 500),
            kind: "imperative",
            inputSchema: cloneSchema(item.inputSchema || item.parameters),
            readOnly: Boolean(item.annotations && item.annotations.readOnlyHint),
          });
        }
      }
    }
  } catch (_) {}

  const collectRoots = (root, out) => {
    out.push(root);
    try {
      const all = root.querySelectorAll ? root.querySelectorAll("*") : [];
      for (const el of all) {
        if (el && el.shadowRoot) collectRoots(el.shadowRoot, out);
      }
    } catch (_) {}
  };
  const domRoots = [];
  collectRoots(document, domRoots);

  const labelsByFor = new Map();
  try {
    for (const root of domRoots) {
      const labelNodes = root.querySelectorAll ? root.querySelectorAll("label[for]") : [];
      for (const lbl of labelNodes) {
        const targetId = lbl.getAttribute("for");
        if (targetId && !labelsByFor.has(targetId)) {
          const text = trunc(lbl.textContent, 240);
          if (text) labelsByFor.set(targetId, text);
        }
      }
    }
  } catch (_) {}

  const findFieldDescription = (el) => {
    const direct = trunc(el.getAttribute("toolparamdescription"), 240);
    if (direct) return direct;
    if (el.id && labelsByFor.has(el.id)) return labelsByFor.get(el.id);
    if (typeof el.closest === "function") {
      const wrapping = el.closest("label");
      if (wrapping) {
        const text = trunc(wrapping.textContent, 240);
        if (text) return text;
      }
    }
    const aria = trunc(el.getAttribute("aria-label"), 240);
    if (aria) return aria;
    return trunc(el.getAttribute("placeholder"), 240);
  };

  try {
    const forms = [];
    for (const root of domRoots) {
      if (!root.querySelectorAll) continue;
      for (const f of root.querySelectorAll("form[toolname]")) forms.push(f);
    }
    for (const form of forms) {
      const name = trunc(form.getAttribute("toolname"), 160);
      if (!name || seen.has(name)) continue;
      const description = trunc(form.getAttribute("tooldescription"), 500);
      const autosubmit = form.hasAttribute("toolautosubmit");

      const properties = {};
      const requiredSet = new Set();
      const radioGroups = new Map();
      const checkboxCounts = new Map();
      const fields = form.querySelectorAll("input, select, textarea");

      for (const el of fields) {
        const fieldName = el.getAttribute("name");
        if (!fieldName) continue;
        const tag = (el.tagName || "").toLowerCase();
        const type = tag === "input" ? (el.getAttribute("type") || "text").toLowerCase() : tag;
        if (type === "submit" || type === "button" || type === "reset" || type === "image") continue;
        if (type === "radio") {
          if (!radioGroups.has(fieldName)) radioGroups.set(fieldName, []);
          radioGroups.get(fieldName).push(el);
        } else if (type === "checkbox") {
          checkboxCounts.set(fieldName, (checkboxCounts.get(fieldName) || 0) + 1);
        }
      }

      const checkboxValues = new Map();
      for (const el of fields) {
        const fieldName = el.getAttribute("name");
        if (!fieldName) continue;
        const tag = (el.tagName || "").toLowerCase();
        const type = tag === "input" ? (el.getAttribute("type") || "text").toLowerCase() : tag;
        if (type === "submit" || type === "button" || type === "reset" || type === "image") continue;

        if (el.required || el.hasAttribute("required")) {
          requiredSet.add(fieldName);
        }

        if (type === "radio") {
          if (properties[fieldName]) continue;
          const group = radioGroups.get(fieldName) || [];
          const options = [];
          let desc = "";
          let defaultVal = null;
          for (const r of group) {
            const val = trunc(r.value, 120);
            if (val && !options.includes(val)) options.push(val);
            if (!desc) desc = findFieldDescription(r);
            if (r.checked) defaultVal = r.value;
          }
          const prop = { type: "string" };
          if (desc) prop.description = desc;
          if (options.length > 0) prop.enum = options;
          if (defaultVal !== null) prop.default = trunc(defaultVal, 120);
          properties[fieldName] = prop;
          continue;
        }

        if (type === "checkbox" && (checkboxCounts.get(fieldName) || 0) > 1) {
          if (!checkboxValues.has(fieldName)) {
            checkboxValues.set(fieldName, []);
            const prop = {
              type: "array",
              items: { type: "string", enum: checkboxValues.get(fieldName) },
            };
            const desc = findFieldDescription(el);
            if (desc) prop.description = desc;
            properties[fieldName] = prop;
          }
          const val = trunc(el.value, 120);
          const list = checkboxValues.get(fieldName);
          if (val && !list.includes(val)) list.push(val);
          continue;
        }

        let prop;
        if (type === "checkbox") {
          prop = { type: "boolean", default: Boolean(el.checked) };
        } else if (type === "number" || type === "range") {
          prop = { type: "number" };
          const rawVal = el.value;
          if (rawVal !== "" && Number.isFinite(Number(rawVal))) {
            prop.default = Number(rawVal);
          }
        } else if (tag === "select") {
          const opts = [];
          for (const opt of el.options || []) {
            if (!opt.disabled) opts.push(trunc(opt.value, 120));
          }
          if (el.multiple) {
            prop = { type: "array", items: { type: "string", enum: opts } };
          } else {
            prop = { type: "string" };
            if (opts.length > 0) prop.enum = opts;
            if (el.value !== "") prop.default = trunc(el.value, 120);
          }
        } else {
          prop = { type: "string" };
          if (type !== "password" && el.value !== "") {
            prop.default = trunc(el.value, 120);
          }
        }

        const desc = findFieldDescription(el);
        if (desc) prop.description = desc;
        properties[fieldName] = prop;
      }

      pushTool({
        name,
        description,
        kind: "declarative",
        autosubmit,
        inputSchema: {
          type: "object",
          properties,
          required: Array.from(requiredSet),
        },
      });
    }
  } catch (_) {}

  return {
    ok: true,
    url: String(typeof location !== "undefined" && location.href ? location.href : ""),
    imperative_count: imperativeCount,
    declarative_count: declarativeCount,
    tools,
  };
})()"""


class _WebMcpCdp(Protocol):
    async def send(self, method: str, params: dict[str, object] | None = None, *, timeout: float | None = None) -> dict[str, object]: ...


def _js_literal(value: object) -> str:
    """Serialize a Python value as an ASCII-safe JS literal."""
    return json.dumps(value, ensure_ascii=True)


def _normalize_policy_label(text: str | None) -> str:
    """Split identifier separators, acronyms, and camelCase so word-boundary policy checks match tool names."""
    if not text:
        return ""
    spaced = _SEP_RE.sub(" ", text)
    spaced = _ACRONYM_RE.sub(r"\1 \2", spaced)
    spaced = _CAMEL_RE.sub(r"\1 \2", spaced)
    return " ".join(spaced.split())


def _truncate_str(value: object, limit: int) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def build_webmcp_call_js(
    tool_name: str,
    arguments: dict[str, object] | None = None,
    *,
    block_destructive: bool = False,
) -> str:
    """Build safe async JS that invokes an imperative WebMCP tool or fills/submits a declarative form."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("tool_name must be a non-empty string")
    args_payload = dict(arguments) if arguments is not None else {}
    tool_lit = _js_literal(tool_name)
    args_lit = _js_literal(args_payload)
    block_lit = "true" if block_destructive else "false"
    pattern_lit = _js_literal(_DESTRUCTIVE_RE.pattern)

    return f"""(async () => {{
  const toolName = {tool_lit};
  const rawArgs = {args_lit};
  const blockDestructive = {block_lit};
  const destructivePattern = {pattern_lit};
  const args = rawArgs && typeof rawArgs === "object" ? rawArgs : {{}};
  const now = () =>
    typeof performance !== "undefined" && typeof performance.now === "function"
      ? performance.now()
      : Date.now();
  const t0 = now();
  const elapsed = () => Math.round((now() - t0) * 100) / 100;

  const normKey = (val) =>
    String(val == null ? "" : val)
      .replace(/\\s+/g, " ")
      .trim()
      .slice(0, 160);
  const destructiveRe = new RegExp(destructivePattern, "i");
  const isDestructiveText = (val) => {{
    if (!val) return false;
    const raw = String(val);
    const spaced = raw
      .replace(/[_\\-./:]+/g, " ")
      .replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2")
      .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
      .replace(/\\s+/g, " ")
      .trim();
    return destructiveRe.test(raw) || destructiveRe.test(spaced);
  }};
  const blockedResult = (kind, reason) => ({{
    ok: false,
    tool_name: toolName,
    kind,
    blocked_by_policy: true,
    error: "Action on destructive target blocked by SecurityPolicy.block_destructive" + (reason ? " (" + reason + ")" : ""),
    result: null,
    elapsed_ms: elapsed(),
  }});

  const toCloneable = (val) => {{
    if (val === undefined) return null;
    try {{
      return JSON.parse(JSON.stringify(val));
    }} catch (_) {{
      return String(val);
    }}
  }};

  const reg = window.__psyWebMcp;
  const entry = reg && typeof reg.get === "function" ? reg.get(toolName) : null;
  if (entry) {{
    if (blockDestructive) {{
      if (
        (entry.annotations && entry.annotations.destructiveHint === true) ||
        isDestructiveText(toolName) ||
        isDestructiveText(entry.rawName) ||
        isDestructiveText(entry.name) ||
        isDestructiveText(entry.rawDescription) ||
        isDestructiveText(entry.description)
      ) {{
        return blockedResult("imperative", "metadata");
      }}
    }}
    if (typeof entry.execute !== "function") {{
      return {{
        ok: false,
        tool_name: toolName,
        kind: "imperative",
        error: "WebMCP tool is not executable: " + toolName,
        elapsed_ms: elapsed(),
      }};
    }}
    try {{
      const output = await Promise.resolve(entry.execute(args));
      return {{
        ok: true,
        tool_name: toolName,
        kind: "imperative",
        result: toCloneable(output),
        elapsed_ms: elapsed(),
      }};
    }} catch (err) {{
      return {{
        ok: false,
        tool_name: toolName,
        kind: "imperative",
        error: String(err && err.message ? err.message : err),
        elapsed_ms: elapsed(),
      }};
    }}
  }}

  const collectRoots = (root, out) => {{
    out.push(root);
    try {{
      const all = root.querySelectorAll ? root.querySelectorAll("*") : [];
      for (const el of all) {{
        if (el && el.shadowRoot) collectRoots(el.shadowRoot, out);
      }}
    }} catch (_) {{}}
  }};
  const domRoots = [];
  collectRoots(document, domRoots);
  const forms = [];
  for (const root of domRoots) {{
    if (!root.querySelectorAll) continue;
    for (const f of root.querySelectorAll("form[toolname]")) forms.push(f);
  }}
  const targetTrim = toolName.trim();
  const targetNorm = normKey(toolName);
  const matchingForms = [];
  let targetForm = null;
  for (const form of forms) {{
    const rawAttr = form.getAttribute("toolname") || "";
    const attrTrim = rawAttr.trim();
    const attrNorm = normKey(rawAttr);
    if (attrTrim === targetTrim || (targetNorm && attrNorm === targetNorm)) {{
      matchingForms.push(form);
      if (!targetForm && attrTrim === targetTrim) targetForm = form;
    }}
  }}
  if (!targetForm && matchingForms.length > 0) targetForm = matchingForms[0];

  if (!targetForm) {{
    return {{
      ok: false,
      tool_name: toolName,
      error: "WebMCP tool not found: " + toolName,
      elapsed_ms: elapsed(),
    }};
  }}

  if (blockDestructive) {{
    if (isDestructiveText(toolName)) return blockedResult("declarative", "name");
    for (const form of matchingForms) {{
      const fields = [
        form.getAttribute("toolname"),
        form.getAttribute("tooldescription"),
        form.getAttribute("description"),
        form.getAttribute("aria-label"),
      ];
      for (const f of fields) {{
        if (isDestructiveText(f)) return blockedResult("declarative", "form_metadata");
      }}
    }}
  }}

  const dispatchFieldEvents = (el) => {{
    el.dispatchEvent(new Event("input", {{ bubbles: true }}));
    el.dispatchEvent(new Event("change", {{ bubbles: true }}));
  }};

  const noSubmit = Boolean(args.__no_submit);
  const filled = [];
  const controls = Array.from(targetForm.querySelectorAll("input, select, textarea"));

  for (const [key, val] of Object.entries(args)) {{
    if (key === "__no_submit") continue;
    const matches = controls.filter((el) => el.getAttribute("name") === key);
    if (matches.length === 0) continue;

    let updated = false;
    for (const el of matches) {{
      const tag = (el.tagName || "").toLowerCase();
      const type = tag === "input" ? (el.getAttribute("type") || "text").toLowerCase() : tag;
      if (type === "checkbox") {{
        if (matches.length > 1 && Array.isArray(val)) {{
          el.checked = val.map(String).includes(el.value);
        }} else {{
          el.checked = Boolean(val);
        }}
        dispatchFieldEvents(el);
        updated = true;
      }} else if (type === "radio") {{
        if (el.value === String(val)) {{
          el.checked = true;
          dispatchFieldEvents(el);
          updated = true;
        }}
      }} else if (tag === "select") {{
        if (el.multiple && Array.isArray(val)) {{
          const wanted = new Set(val.map(String));
          for (const opt of el.options || []) {{
            opt.selected = wanted.has(opt.value);
          }}
        }} else {{
          el.value = String(val == null ? "" : val);
        }}
        dispatchFieldEvents(el);
        updated = true;
      }} else {{
        el.value = String(val == null ? "" : val);
        dispatchFieldEvents(el);
        updated = true;
      }}
    }}
    if (updated) filled.push(key);
  }}

  let submitted = false;
  let prevented = false;
  const shouldSubmit = targetForm.hasAttribute("toolautosubmit") && !noSubmit;
  if (shouldSubmit) {{
    const submitEvent = new Event("submit", {{ bubbles: true, cancelable: true }});
    const notPrevented = targetForm.dispatchEvent(submitEvent);
    submitted = true;
    prevented = !notPrevented;
  }}

  const result = {{
    filled,
    submitted,
    prevented,
    action: targetForm.getAttribute("action") || "",
    method: (targetForm.getAttribute("method") || "GET").toUpperCase(),
  }};

  return {{
    ok: true,
    tool_name: toolName,
    kind: "declarative",
    filled,
    submitted,
    prevented,
    result,
    elapsed_ms: elapsed(),
  }};
}})()"""


def _format_param_signature(schema: object) -> str:
    if not isinstance(schema, dict):
        return ""
    props = schema.get("properties")
    if not isinstance(props, dict) or not props:
        return ""
    required_raw = schema.get("required")
    required = {str(r) for r in required_raw} if isinstance(required_raw, list) else set()
    parts: list[str] = []
    for key, spec in props.items():
        ptype = spec.get("type", "any") if isinstance(spec, dict) else "any"
        suffix = "*" if str(key) in required else ""
        parts.append(f"{key}{suffix}: {ptype}")
    return ", ".join(parts)


def format_webmcp_catalog(discovery: dict[str, object]) -> dict[str, object]:
    """Produce a compact, token-efficient summary of discovered WebMCP tools."""
    raw_tools = discovery.get("tools") if isinstance(discovery, dict) else None
    normalized_tools: list[dict[str, object]] = []
    imperative_count = 0
    declarative_count = 0

    if isinstance(raw_tools, list):
        for item in raw_tools:
            if not isinstance(item, dict):
                continue
            name = _truncate_str(item.get("name"), _DEFAULT_MAX_NAME)
            if not name:
                continue
            kind = str(item.get("kind") or "imperative")
            if kind == "declarative":
                declarative_count += 1
            else:
                imperative_count += 1
            schema = item.get("inputSchema")
            if not isinstance(schema, dict):
                schema = {"type": "object", "properties": {}, "required": []}
            entry: dict[str, object] = {
                "name": name,
                "kind": kind,
                "description": _truncate_str(item.get("description"), _DEFAULT_MAX_DESCRIPTION),
                "inputSchema": schema,
            }
            if kind == "declarative":
                entry["autosubmit"] = bool(item.get("autosubmit", False))
            else:
                entry["readOnly"] = bool(item.get("readOnly", False))
            normalized_tools.append(entry)

    if not normalized_tools:
        compact_text = "No WebMCP tools discovered."
        estimated_tokens = max(1, (len(compact_text) + 3) // 4)
    else:
        lines: list[str] = []
        for tool in normalized_tools:
            tag = tool["kind"]
            if tool.get("autosubmit"):
                tag = f"{tag}, autosubmit"
            sig = _format_param_signature(tool["inputSchema"])
            desc = tool["description"]
            desc_part = f": {desc}" if desc else ""
            lines.append(f"- {tool['name']} [{tag}] ({sig}){desc_part}")
        compact_text = "\n".join(lines)
        estimated_tokens = max(1, (len(compact_text) + 3) // 4)

    return {
        "tool_count": len(normalized_tools),
        "imperative_count": imperative_count,
        "declarative_count": declarative_count,
        "tools": normalized_tools,
        "compact_text": compact_text,
        "estimated_tokens": estimated_tokens,
    }


async def discover_webmcp_tools(cdp: _WebMcpCdp) -> dict[str, object]:
    """Discover imperative and declarative WebMCP tools in the active CDP page."""
    try:
        resp = await cdp.send(
            "Runtime.evaluate",
            {"expression": WEBMCP_DISCOVER_JS, "returnByValue": True},
        )
    except (OSError, RuntimeError, TimeoutError, AttributeError, TypeError, ValueError):
        empty = format_webmcp_catalog({})
        return {"ok": True, "url": "", **empty}

    if not isinstance(resp, dict) or resp.get("exceptionDetails"):
        empty = format_webmcp_catalog({})
        return {"ok": True, "url": "", **empty}

    res_obj = resp.get("result")
    value = res_obj.get("value") if isinstance(res_obj, dict) else None
    if not isinstance(value, dict):
        empty = format_webmcp_catalog({})
        return {"ok": True, "url": "", **empty}

    catalog = format_webmcp_catalog(value)
    return {
        "ok": True,
        "url": _truncate_str(value.get("url"), 512),
        **catalog,
    }


async def call_webmcp_tool(
    cdp: _WebMcpCdp,
    tool_name: str,
    arguments: dict[str, object] | None = None,
    *,
    policy: SecurityPolicy | None = None,
    allow_destructive: bool = False,
) -> dict[str, object]:
    """Invoke a WebMCP tool with destructive-action policy gating and secret redaction."""
    effective_policy = policy if policy is not None else SecurityPolicy()
    args = dict(arguments) if arguments is not None else {}

    tool_key = _truncate_str(tool_name, _DEFAULT_MAX_NAME)
    if effective_policy.block_destructive and not allow_destructive:
        discovery = await discover_webmcp_tools(cdp)
        descriptions: list[str] = []
        raw_tools = discovery.get("tools", [])
        for item in (raw_tools if isinstance(raw_tools, list) else []):
            if (
                isinstance(item, dict)
                and _truncate_str(item.get("name"), _DEFAULT_MAX_NAME) == tool_key
            ):
                desc = str(item.get("description") or "")
                if desc:
                    descriptions.append(desc)
        try:
            enforce_destructive_policy(
                _normalize_policy_label(tool_name),
                effective_policy,
                allow_destructive=allow_destructive,
            )
            for description in descriptions:
                enforce_destructive_policy(
                    _normalize_policy_label(description),
                    effective_policy,
                    allow_destructive=allow_destructive,
                )
        except PermissionError as exc:
            return {
                "ok": False,
                "tool_name": tool_name,
                "blocked_by_policy": True,
                "error": str(exc),
                "result": None,
            }

    expr = build_webmcp_call_js(
        tool_name,
        args,
        block_destructive=bool(effective_policy.block_destructive and not allow_destructive),
    )
    try:
        resp = await cdp.send(
            "Runtime.evaluate",
            {
                "expression": expr,
                "awaitPromise": True,
                "returnByValue": True,
            },
        )
    except (OSError, RuntimeError, TimeoutError, AttributeError, TypeError, ValueError) as exc:
        return {
            "ok": False,
            "tool_name": tool_name,
            "error": str(exc),
            "result": None,
        }

    if not isinstance(resp, dict):
        return {
            "ok": False,
            "tool_name": tool_name,
            "error": "Unexpected CDP response",
            "result": None,
        }

    exc_details = resp.get("exceptionDetails")
    if isinstance(exc_details, dict):
        exc_obj = exc_details.get("exception")
        msg = (
            exc_obj.get("description")
            if isinstance(exc_obj, dict) and exc_obj.get("description")
            else exc_details.get("text", "JavaScript evaluation error")
        )
        return {
            "ok": False,
            "tool_name": tool_name,
            "error": str(msg),
            "result": None,
        }

    res_obj = resp.get("result")
    value = res_obj.get("value") if isinstance(res_obj, dict) else None
    if not isinstance(value, dict):
        return {
            "ok": False,
            "tool_name": tool_name,
            "error": "WebMCP evaluation returned non-object result",
            "result": value,
        }

    if effective_policy.redact_secrets:
        redacted = redact_sensitive_data(value)
        return redacted if isinstance(redacted, dict) else value
    return value
