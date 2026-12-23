# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The Software Factory's licensed code (design §11.1).

Importing the package imports nothing else: its routes are combined in
:mod:`src.ee.factory.routes`, which ``src.ee._router_for("factory")`` imports
only when it mounts them, and the pipeline registers its result hook only
when its worker starts (:func:`src.ee.factory.pipeline.start_worker`). So
``from src.ee.factory import entitlement`` on an instance with the factory
off (CELMIS_FACTORY_ENABLED) loads no router and registers no hook.
"""
