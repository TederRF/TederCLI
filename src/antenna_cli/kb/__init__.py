"""Knowledge base loader. Data lives in `data/*.yaml` and every entry must cite a source."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ..errors import not_found
from ..schemas import Substrate


class SubstrateEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    er: float = Field(gt=1.0)
    tand: float = Field(gt=0.0)
    default_h_mm: float = Field(gt=0.0)
    stock_h_mm: list[float] = Field(min_length=1)
    cu_t_mm: float = Field(gt=0.0)
    test_freq_ghz: float | None
    verified: bool
    source_kind: Literal["datasheet", "project_baseline"]
    source: str = Field(min_length=10)
    retrieved: str
    loss_class: Literal["very_low", "low", "medium", "high"]
    cost: Literal["low", "medium", "high"]
    flexible: bool
    notes: str = ""

    def to_substrate(self, h_mm: float | None = None) -> Substrate:
        return Substrate(
            id=self.id,
            name=self.name,
            er=self.er,
            tand=self.tand,
            h_mm=h_mm if h_mm is not None else self.default_h_mm,
            cu_t_mm=self.cu_t_mm,
            source=self.source,
        )


class FeedEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    ground: str
    implemented: bool
    multilayer: bool
    needs_via: bool
    pros: list[str]
    cons: list[str]
    source: str = Field(min_length=10)


class TypeEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    family: str | None
    supported: bool = True
    support_note: str = ""
    image_roles: list[str]
    polarization: str
    bandwidth_class: str
    gain_class: str
    pattern: str
    ground: str
    size_wavelengths: float
    min_substrate_h_over_lambda: float
    max_substrate_h_over_lambda: float
    pros: list[str]
    cons: list[str]
    source: str = Field(min_length=10)
    #: How the antenna radiates, in one or two sentences.
    principle: str = ""
    #: Closed-form starting dimensions and the main tuning knob.
    sizing: str = ""
    #: Strongest evidence this tool has for the type (golden run, tests only, none).
    evidence: str = "geometry and fake-engine tests only; no published real-HFSS golden"


class TechniqueEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    purpose: str
    effect: str
    families: list[str]
    source: str = Field(min_length=10)


def _load(name: str) -> list[dict[str, Any]]:
    text = resources.files("antenna_cli.kb").joinpath("data", f"{name}.yaml").read_text("utf-8")
    data = yaml.safe_load(text)
    items = data[name]
    assert isinstance(items, list)
    return items


@lru_cache(maxsize=1)
def substrates() -> dict[str, SubstrateEntry]:
    return {e.id: e for e in (SubstrateEntry(**d) for d in _load("substrates"))}


@lru_cache(maxsize=1)
def feeds() -> dict[str, FeedEntry]:
    return {e.id: e for e in (FeedEntry(**d) for d in _load("feeds"))}


@lru_cache(maxsize=1)
def types() -> dict[str, TypeEntry]:
    return {e.id: e for e in (TypeEntry(**d) for d in _load("types"))}


@lru_cache(maxsize=1)
def techniques() -> dict[str, TechniqueEntry]:
    return {e.id: e for e in (TechniqueEntry(**d) for d in _load("techniques"))}


def get_substrate(sid: str) -> SubstrateEntry:
    try:
        return substrates()[sid]
    except KeyError:
        raise not_found(
            f"unknown substrate {sid!r}", "UNKNOWN_SUBSTRATE", known=sorted(substrates())
        ) from None


def get_type(tid: str) -> TypeEntry:
    try:
        return types()[tid]
    except KeyError:
        raise not_found(f"unknown type {tid!r}", "UNKNOWN_TYPE", known=sorted(types())) from None


def get_feed(fid: str) -> FeedEntry:
    try:
        return feeds()[fid]
    except KeyError:
        raise not_found(f"unknown feed {fid!r}", "UNKNOWN_FEED", known=sorted(feeds())) from None


def collection(kind: str) -> dict[str, BaseModel]:
    tables: dict[str, dict[str, Any]] = {
        "substrates": substrates(),
        "feeds": feeds(),
        "types": types(),
        "techniques": techniques(),
    }
    if kind not in tables:
        raise not_found(f"unknown kb collection {kind!r}", "UNKNOWN_COLLECTION", known=list(tables))
    return tables[kind]
