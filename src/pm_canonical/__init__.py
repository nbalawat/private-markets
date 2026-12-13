"""Private Markets Canonical Data Model (PM-CDM) toolkit.

* ``model``     - load the versioned canonical model (model/canonical/*.yaml), vocabularies and glossary
* ``mapping``   - declarative client adapters: bronze (client-specific) -> canonical (standard)
* ``contracts`` - data-quality expectations generated from the model
* ``client``    - client configuration (feeds, mappings, enabled modules, overrides)
"""

from .client import ClientConfig, load_client
from .contracts import expectations_for
from .model import CanonicalModel, load_model

__all__ = ["CanonicalModel", "ClientConfig", "expectations_for", "load_client", "load_model"]
__version__ = "1.0.0"
