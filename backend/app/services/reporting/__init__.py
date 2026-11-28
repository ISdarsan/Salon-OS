"""Phase 10 reporting services (see docs/architecture/PHASE10_DESIGN.md).

All aggregation is SQL GROUP BY through the request session, so forced row-level security applies to every number.
The only SECURITY DEFINER object is the staff-own helper `own_service_counts` (migration 0013).
"""
