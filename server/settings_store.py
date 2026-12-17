# SPDX-License-Identifier: Apache-2.0
"""Local non-tracked user settings store (API key file paths, defaults, Blender path)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "local" / "config.json"

PROVIDER_SPECS: Dict[str, Dict[str, Any]] = {
    "tokenhub": {
        "label": "腾讯云 TokenHub (Tripo 3D API)",
        "env_vars": ("TOKENHUB_API_KEY",),
        "file_env_vars": ("TOKENHUB_KEY_FILE",),
        "capabilities": ["3d"],
        "default_base_url": "https://tokenhub.tencentmaas.com",
        "builtin": False,
    },
    "tripo_cn": {
        "label": "Tripo 官方 API v3 (国内站)",
        "env_vars": ("TRIPO_CN_API_KEY", "TRIPO_API_KEY"),
        "file_env_vars": ("TRIPO_CN_KEY_FILE", "TRIPO_KEY_FILE"),
        "capabilities": ["image", "3d"],
        "default_base_url": "https://openapi.tripo3d.com/v3",
        "builtin": False,
    },
    "tripo_global": {
        "label": "Tripo 官方 API v3 (国际站)",
        "env_vars": ("TRIPO_GLOBAL_API_KEY", "TRIPO_API_KEY"),
        "file_env_vars": ("TRIPO_GLOBAL_KEY_FILE", "TRIPO_KEY_FILE"),
        "capabilities": ["image", "3d"],
        "default_base_url": "https://openapi.tripo3d.ai/v3",
        "builtin": False,
    },
    "gemini": {
        "label": "Gemini 生图 / 审图模型",
        "env_vars": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        "file_env_vars": ("GEMINI_KEY_FILE",),
        "capabilities": ["image"],
        "default_base_url": "https://generativelanguage.googleapis.com",
        "builtin": False,
    },
    "openai": {
        "label": "OpenAI GPT Image 生图 / 修图",
        "env_vars": ("OPENAI_API_KEY",),
        "file_env_vars": ("OPENAI_KEY_FILE",),
        "capabilities": ["image"],
        "default_base_url": "https://api.openai.com/v1",
        "builtin": False,
    },
    "manual_web": {
        "label": "手动 / Agent 浏览器工作流 (无需密钥)",
        "env_vars": (),
        "file_env_vars": (),
        "capabilities": ["image", "3d"],
        "default_base_url": "",
        "builtin": True,
    },
    "tripo_web_cn": {
        "label": "Tripo 网页端 国内站（多候选）",
        "env_vars": (),
        "file_env_vars": (),
        "capabilities": ["3d"],
        "default_base_url": "https://studio.tripo3d.com",
        "builtin": True,
    },
    "tripo_web_global": {
        "label": "Tripo 网页端 国际站（多候选）",
        "env_vars": (),
        "file_env_vars": (),
        "capabilities": ["3d"],
        "default_base_url": "https://studio.tripo3d.ai",
        "builtin": True,
    },
}

MANAGED_KEY_PROVIDERS = ("tokenhub", "tripo_cn", "tripo_global", "gemini", "openai")
ALLOWED_IMAGE_PROVIDERS = ("tripo_cn", "tripo_global", "gemini", "openai", "manual_web")
ALLOWED_MODEL_PROVIDERS = (
    "tokenhub",
    "tripo_cn",
    "tripo_global",
    "tripo_web_cn",
    "tripo_web_global",
    "manual_web",
)


def _default_settings_doc() -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "defaults": {
            "image_provider": "tripo_cn",
            "model_provider": "tokenhub",
            "agent_price_lookup": False,
        },
        "blender_bin": "",
        "providers": {
            k: {"key_file": "", "base_url": ""}
            for k in MANAGED_KEY_PROVIDERS
        },
    }


def _read_key_file(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"API key file not found: {path}")
    key = path.read_text(encoding="utf-8").strip()
    if not key:
        raise ValueError(f"API key file is empty: {path}")
    return key


class SettingsStore:
    """Manages gitignored local/config.json and optional imported key files."""

    def __init__(self, config_path: Optional[os.PathLike[str] | str] = None) -> None:
        raw = config_path or os.environ.get("ACC_CONFIG_FILE", "").strip() or DEFAULT_CONFIG_PATH
        self.config_path = Path(raw).expanduser().resolve()

    @property
    def keys_dir(self) -> Path:
        return self.config_path.parent / "keys"

    def resolve_path(self, raw_path: str) -> Path:
        expanded = Path(raw_path).expanduser()
        if not expanded.is_absolute():
            return (REPO_ROOT / expanded).resolve()
        return expanded.resolve()

    def display_path(self, path: Path) -> str:
        resolved = path.resolve()
        try:
            return resolved.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            pass
        try:
            rel_home = resolved.relative_to(Path.home().resolve())
            return f"~/{rel_home.as_posix()}"
        except ValueError:
            return str(resolved)

    def display_config_path(self) -> str:
        return self.display_path(self.config_path)

    def load(self) -> Dict[str, Any]:
        doc = _default_settings_doc()
        if not self.config_path.is_file():
            return doc
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return doc
        if not isinstance(raw, dict):
            return doc

        raw_defs = raw.get("defaults")
        if isinstance(raw_defs, dict):
            doc["defaults"]["agent_price_lookup"] = raw_defs.get("agent_price_lookup") is True
            if raw_defs.get("image_provider") in ALLOWED_IMAGE_PROVIDERS:
                doc["defaults"]["image_provider"] = raw_defs["image_provider"]
            if raw_defs.get("model_provider") in ALLOWED_MODEL_PROVIDERS:
                doc["defaults"]["model_provider"] = raw_defs["model_provider"]

        if isinstance(raw.get("blender_bin"), str):
            doc["blender_bin"] = raw["blender_bin"].strip()

        raw_provs = raw.get("providers")
        if isinstance(raw_provs, dict):
            for key in MANAGED_KEY_PROVIDERS:
                item = raw_provs.get(key)
                if isinstance(item, dict):
                    kf = item.get("key_file")
                    bu = item.get("base_url")
                    doc["providers"][key] = {
                        "key_file": kf.strip() if isinstance(kf, str) else "",
                        "base_url": bu.strip() if isinstance(bu, str) else "",
                    }
        return doc

    def _atomic_write(self, doc: Dict[str, Any]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.config_path)

    def save(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        doc = self.load()
        if "defaults" in updates and isinstance(updates["defaults"], dict):
            d = updates["defaults"]
            if "agent_price_lookup" in d:
                if not isinstance(d["agent_price_lookup"], bool):
                    raise ValueError("agent_price_lookup 必须为布尔值。")
                doc["defaults"]["agent_price_lookup"] = d["agent_price_lookup"]
            if "image_provider" in d:
                ip = str(d["image_provider"]).strip()
                if ip not in ALLOWED_IMAGE_PROVIDERS:
                    raise ValueError(f"Unsupported default image_provider: {ip!r}")
                doc["defaults"]["image_provider"] = ip
            if "model_provider" in d:
                mp = str(d["model_provider"]).strip()
                if mp not in ALLOWED_MODEL_PROVIDERS:
                    raise ValueError(f"Unsupported default model_provider: {mp!r}")
                doc["defaults"]["model_provider"] = mp

        if "blender_bin" in updates:
            doc["blender_bin"] = str(updates["blender_bin"] or "").strip()

        if "providers" in updates and isinstance(updates["providers"], dict):
            for key, item in updates["providers"].items():
                if key not in MANAGED_KEY_PROVIDERS:
                    raise ValueError(f"Unsupported configurable provider: {key!r}")
                if not isinstance(item, dict):
                    raise ValueError(f"Provider settings for {key!r} must be an object")
                cur = doc["providers"].setdefault(key, {"key_file": "", "base_url": ""})
                if "key_file" in item:
                    cur["key_file"] = str(item["key_file"] or "").strip()
                if "base_url" in item:
                    cur["base_url"] = str(item["base_url"] or "").strip()

        self._atomic_write(doc)
        return doc

    def import_key_file(self, provider: str, content: str, filename: str = "") -> Dict[str, Any]:
        del filename  # extension/name is normalized to managed <provider>_key.txt
        if provider not in MANAGED_KEY_PROVIDERS:
            raise ValueError(f"Unsupported provider for key import: {provider!r}")
        cleaned = str(content or "").strip()
        if not cleaned:
            raise ValueError("导入的密钥文件内容为空")
        if "\x00" in cleaned or len(cleaned) > 4096:
            raise ValueError("密钥文件格式无效（需为单行或多行短文本 API Key）")
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        if len(lines) > 1:
            raise ValueError("密钥文件仅应包含 1 条 API Key（检测到多行非空内容）")
        key_val = lines[0]

        self.keys_dir.mkdir(parents=True, exist_ok=True)
        dest = self.keys_dir / f"{provider}_key.txt"
        dest.write_text(key_val + "\n", encoding="utf-8")
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass

        return self.save({"providers": {provider: {"key_file": self.display_path(dest)}}})

    def clear_key_file(self, provider: str, delete_managed_file: bool = True) -> Dict[str, Any]:
        if provider not in MANAGED_KEY_PROVIDERS:
            raise ValueError(f"Unsupported provider for clear: {provider!r}")
        if delete_managed_file:
            managed = self.keys_dir / f"{provider}_key.txt"
            if managed.exists():
                managed.unlink(missing_ok=True)
        return self.save({"providers": {provider: {"key_file": ""}}})

    def _resolve_key_with_meta(
        self, provider: str, explicit_key_file: Optional[str] = None
    ) -> Tuple[Optional[str], Dict[str, Any]]:
        spec = PROVIDER_SPECS.get(provider)
        if spec is None:
            raise ValueError(f"Unknown provider: {provider!r}")
        if spec.get("builtin"):
            return None, {"configured": True, "source": "builtin", "source_detail": "无需密钥"}

        doc = self.load()
        cfg = doc["providers"].get(provider, {})
        cfg_file = cfg.get("key_file", "")

        def _base_info() -> Dict[str, Any]:
            info: Dict[str, Any] = {
                "configured": False,
                "source": "none",
                "source_detail": "",
                "configured_key_file": cfg_file,
                "resolved_path": "",
                "file_exists": None,
                "key_length": 0,
                "error": "",
            }
            if cfg_file:
                rp = self.resolve_path(cfg_file)
                info["resolved_path"] = self.display_path(rp)
                info["file_exists"] = rp.is_file()
            return info

        info = _base_info()

        # 1. Explicit argument
        if explicit_key_file and str(explicit_key_file).strip():
            rp = self.resolve_path(str(explicit_key_file).strip())
            try:
                val = _read_key_file(rp)
                info.update(
                    {
                        "configured": True,
                        "source": "explicit_file",
                        "source_detail": self.display_path(rp),
                        "resolved_path": self.display_path(rp),
                        "file_exists": True,
                        "key_length": len(val),
                    }
                )
                return val, info
            except Exception as exc:
                info.update(
                    {
                        "resolved_path": self.display_path(rp),
                        "file_exists": rp.is_file(),
                        "error": str(exc),
                    }
                )
                return None, info

        # 2. Direct environment variable
        for ev in spec["env_vars"]:
            val = os.environ.get(ev, "").strip()
            if val:
                info.update(
                    {
                        "configured": True,
                        "source": "env",
                        "source_detail": ev,
                        "key_length": len(val),
                    }
                )
                return val, info

        # 3. Environment variable pointing to key file
        for fev in spec["file_env_vars"]:
            raw_fp = os.environ.get(fev, "").strip()
            if raw_fp:
                rp = self.resolve_path(raw_fp)
                try:
                    val = _read_key_file(rp)
                    info.update(
                        {
                            "configured": True,
                            "source": "env_file",
                            "source_detail": f"{fev} -> {self.display_path(rp)}",
                            "resolved_path": self.display_path(rp),
                            "file_exists": True,
                            "key_length": len(val),
                        }
                    )
                    return val, info
                except Exception as exc:
                    info.update(
                        {
                            "resolved_path": self.display_path(rp),
                            "file_exists": rp.is_file(),
                            "error": str(exc),
                        }
                    )
                    return None, info

        # 4. Configured file path in local/config.json
        if cfg_file:
            rp = self.resolve_path(cfg_file)
            try:
                val = _read_key_file(rp)
                info.update(
                    {
                        "configured": True,
                        "source": "config_file",
                        "source_detail": self.display_path(rp),
                        "resolved_path": self.display_path(rp),
                        "file_exists": True,
                        "key_length": len(val),
                    }
                )
                return val, info
            except Exception as exc:
                info["error"] = str(exc)
                return None, info

        return None, info

    def resolve_provider_key(self, provider: str, explicit_key_file: Optional[str] = None) -> str:
        val, info = self._resolve_key_with_meta(provider, explicit_key_file=explicit_key_file)
        if val:
            return val
        if info.get("error"):
            raise FileNotFoundError(info["error"])
        spec = PROVIDER_SPECS[provider]
        env_hint = " / ".join(spec["env_vars"] + spec["file_env_vars"])
        raise FileNotFoundError(
            f"{provider} API key not configured: set key file in local/config.json or env ({env_hint})"
        )

    def resolve_provider_base_url(self, provider: str) -> str:
        spec = PROVIDER_SPECS.get(provider, {})
        doc = self.load()
        custom = doc["providers"].get(provider, {}).get("base_url", "").strip()
        return custom or str(spec.get("default_base_url", ""))

    def inspect_providers(self) -> Dict[str, Any]:
        """Return safe boolean/path status metadata for all providers (NEVER returns secret text)."""
        doc = self.load()
        out: Dict[str, Any] = {}
        for key, spec in PROVIDER_SPECS.items():
            _, meta = self._resolve_key_with_meta(key)
            cfg = doc["providers"].get(key, {})
            out[key] = {
                "label": spec["label"],
                "capabilities": list(spec["capabilities"]),
                "builtin": bool(spec.get("builtin", False)),
                "env_var": spec["env_vars"][0] if spec["env_vars"] else "",
                "key_file_env": spec["file_env_vars"][0] if spec["file_env_vars"] else "",
                "default_base_url": spec.get("default_base_url", ""),
                "base_url": cfg.get("base_url", ""),
                **meta,
            }
        return out

    def inspect_blender(self, active_bin: str) -> Dict[str, Any]:
        doc = self.load()
        configured = doc.get("blender_bin", "")
        return {
            "configured_bin": configured,
            "active_bin": active_bin,
            "exists": bool(active_bin and Path(active_bin).exists()),
        }
