"""Investigation agents. Each agent = prompt + output schema + deterministic offline reasoner.

Agents never execute anything: they read evidence gathered by deterministic tools and return validated,
structured judgements. Only Warden can change infrastructure, and only from an allowlisted catalogue.
"""
