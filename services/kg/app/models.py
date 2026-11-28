"""
Knowledge Graph Service — SQLAlchemy Models (PostgreSQL Metadata)

Tracks graph sync status and metadata in PostgreSQL.
Neo4j stores the actual graph structure.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Index, Integer,
    String, Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class GraphSyncJob(Base):
    """
    Tracks graph synchronization jobs.
    
    Records when entities are synced from Clinical Service to Neo4j.
    """
    
    __tablename__ = "graph_sync_jobs"
    __table_args__ = (
        Index("idx_sync_tenant", "tenant_id"),
        Index("idx_sync_patient", "patient_id"),
        Index("idx_sync_status", "status"),
        Index("idx_sync_created", "created_at"),
        {"schema": "kg_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True))  # Nullable for full-tenant syncs
    
    # Job details
    job_type = Column(String(50), nullable=False)  # patient_sync, entity_sync, relationship_sync
    status = Column(String(50), default="pending")  # pending, running, completed, failed
    
    # Processing stats
    entities_processed = Column(Integer, default=0)
    nodes_created = Column(Integer, default=0)
    nodes_updated = Column(Integer, default=0)
    relationships_created = Column(Integer, default=0)
    
    # Errors
    error_message = Column(Text)
    error_details = Column(JSONB)
    
    # Timing
    started_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    duration_seconds = Column(Integer)
    
    # Metadata
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class GraphQuery(Base):
    """
    Stores frequently used graph queries for optimization.
    
    Tracks query performance and caching.
    """
    
    __tablename__ = "graph_queries"
    __table_args__ = (
        Index("idx_query_tenant", "tenant_id"),
        Index("idx_query_type", "query_type"),
        Index("idx_query_cached", "is_cached"),
        {"schema": "kg_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    
    # Query identification
    query_type = Column(String(50), nullable=False)  # patient_graph, condition_timeline, etc.
    query_hash = Column(String(64), nullable=False, unique=True)  # For deduplication
    
    # Query details
    cypher_query = Column(Text, nullable=False)
    parameters = Column(JSONB)
    
    # Performance
    execution_count = Column(Integer, default=0)
    avg_execution_time_ms = Column(Integer)
    last_execution_time_ms = Column(Integer)
    
    # Caching
    is_cached = Column(Boolean, default=False)
    cache_key = Column(String(255))
    cache_ttl_seconds = Column(Integer)
    
    # Metadata
    created_at = Column(DateTime(timezone=True), default=utcnow)
    last_executed_at = Column(DateTime(timezone=True))
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class GraphNode(Base):
    """
    Metadata about nodes in the graph.
    
    Lightweight tracking of node types and relationships.
    Actual node data is in Neo4j.
    """
    
    __tablename__ = "graph_nodes"
    __table_args__ = (
        Index("idx_node_tenant", "tenant_id"),
        Index("idx_node_neo4j", "neo4j_element_id"),
        Index("idx_node_type", "node_type"),
        Index("idx_node_source", "source_entity_id"),
        {"schema": "kg_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    
    # Neo4j reference
    neo4j_element_id = Column(String(255), nullable=False, unique=True)
    
    # Node details
    node_type = Column(String(50), nullable=False)  # Patient, Condition, Medication, etc.
    labels = Column(JSONB)  # Neo4j labels
    
    # Source tracking
    source_entity_id = Column(UUID(as_uuid=True))  # Link to clinical_schema.resolved_entities
    source_service = Column(String(50))  # clinical, fhir, patient
    
    # Status
    is_active = Column(Boolean, default=True)
    last_synced_at = Column(DateTime(timezone=True), default=utcnow)
    
    # Metadata
    properties_summary = Column(JSONB)  # Key properties for quick access
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
