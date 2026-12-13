"""Client configuration: which feeds a client delivers, how they map to the canonical model,
which product modules are enabled and which product parameters are overridden.

clients/<client_id>/
  client.yaml          identity, feeds (bronze), enabled modules, parameter overrides
  mappings/*.yaml      one or more entity mappings (bronze feed -> canonical entity)
"""

from __future__ import annotations

import glob
import os
from dataclasses import dataclass, field

import yaml

DEFAULT_CLIENTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "clients"))
MODULES = ("fund_administration", "private_equity", "private_credit", "investor_reporting", "fund_finance")


@dataclass
class Feed:
    name: str
    system: str
    folder: str
    format: str
    description: str = ""
    options: dict = field(default_factory=dict)


@dataclass
class ClientConfig:
    client_id: str
    name: str
    base_currency: str
    modules: list[str]
    feeds: list[Feed]
    mappings: dict[str, dict]  # canonical entity -> mapping spec
    parameters: dict
    path: str

    def feed(self, name: str) -> Feed:
        return next(f for f in self.feeds if f.name == name)


def load_client(client: str, clients_dir: str = DEFAULT_CLIENTS_DIR) -> ClientConfig:
    path = client if os.path.isdir(client) else os.path.join(clients_dir, client)
    doc = yaml.safe_load(open(os.path.join(path, "client.yaml")))
    feeds = [Feed(**f) for f in doc["feeds"]]
    mappings: dict[str, dict] = {}
    for mf in sorted(glob.glob(os.path.join(path, "mappings", "*.yaml"))):
        for m in yaml.safe_load(open(mf))["mappings"]:
            if m["entity"] in mappings:
                raise ValueError(f"{client}: entity {m['entity']} mapped twice")
            mappings[m["entity"]] = m
    unknown_modules = set(doc.get("modules", [])) - set(MODULES)
    if unknown_modules:
        raise ValueError(f"{client}: unknown modules {unknown_modules}")
    feed_names = {f.name for f in feeds}
    for e, m in mappings.items():
        if m["source"] not in feed_names:
            raise ValueError(f"{client}: mapping for {e} reads unknown feed {m['source']}")
    return ClientConfig(client_id=doc["client_id"], name=doc["name"], base_currency=doc.get("base_currency", "USD"),
                        modules=list(doc.get("modules", MODULES)), feeds=feeds, mappings=mappings,
                        parameters=doc.get("parameters", {}), path=path)
