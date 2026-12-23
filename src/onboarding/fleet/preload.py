"""Imported once by the fork server. Workers forked from it start in milliseconds."""

import gc

import onboarding.fleet.worker  # noqa: F401

# Frozen objects are skipped by the collector, so forked workers keep sharing their memory.
gc.collect()
gc.freeze()
