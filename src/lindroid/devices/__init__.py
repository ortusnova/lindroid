"""Device profiles: one TOML file per supported phone, named by codename."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class Device:
    codename: str
    name: str
    soc: str
    role: str
    lineage: dict
    linux: dict
    gpt: dict | None = None
    identity: dict | None = None

    @property
    def protected(self) -> frozenset[str]:
        ident = self.identity or {}
        return frozenset(ident.get("static", [])) | frozenset(ident.get("live", []))


class UnknownDevice(LookupError):
    pass


def _profiles():
    return sorted(
        p for p in resources.files(__package__).iterdir() if p.name.endswith(".toml")
    )


def load(codename: str) -> Device:
    for path in _profiles():
        if path.name == f"{codename}.toml":
            data = tomllib.loads(path.read_text())
            if data.get("codename") != codename:
                raise ValueError(f"{path.name}: codename does not match file name")
            return Device(
                codename=data["codename"],
                name=data["name"],
                soc=data["soc"],
                role=data["role"],
                lineage=data["lineage"],
                linux=data["linux"],
                gpt=data.get("gpt"),
                identity=data.get("identity"),
            )
    raise UnknownDevice(codename)


def all_devices() -> list[Device]:
    return [load(p.name.removesuffix(".toml")) for p in _profiles()]
