"""The model forwarder in front of LiteLLM for server engines (src/factory_forwarder/app.py).

Generic infrastructure, AGPL like the gateway it guards: it knows nothing of
runs, tasks or licences, only the shape of a run key and two model routes.
It is not part of the factory package (src/factory/), and it runs no program
and no git. ``python -m src.factory_forwarder`` serves it (compose service
``factory-forwarder``, profile ``factory``).
"""
