"""
Knowledge Graph Service — Graph Schema

Defines node types, relationships, and constraints for the clinical knowledge graph.
"""

from enum import Enum
from typing import Dict, List


class NodeType(str, Enum):
    """Supported node types in the knowledge graph."""
    PATIENT = "Patient"
    CONDITION = "Condition"
    MEDICATION = "Medication"
    PROCEDURE = "Procedure"
    OBSERVATION = "Observation"
    ENCOUNTER = "Encounter"
    ORGANIZATION = "Organization"
    PRACTITIONER = "Practitioner"
    INVESTIGATION_ORDER = "InvestigationOrder"


class RelationshipType(str, Enum):
    """Relationship types in the knowledge graph."""
    # Patient relationships
    HAS_CONDITION = "HAS_CONDITION"
    TAKES_MEDICATION = "TAKES_MEDICATION"
    UNDERWENT_PROCEDURE = "UNDERWENT_PROCEDURE"
    HAS_OBSERVATION = "HAS_OBSERVATION"
    HAD_ENCOUNTER = "HAD_ENCOUNTER"
    
    # Clinical relationships
    TREATED_WITH = "TREATED_WITH"  # Condition -> Medication
    DIAGNOSED_DURING = "DIAGNOSED_DURING"  # Condition -> Encounter
    PRESCRIBED_FOR = "PRESCRIBED_FOR"  # Medication -> Condition
    PERFORMED_DURING = "PERFORMED_DURING"  # Procedure -> Encounter
    MEASURED_DURING = "MEASURED_DURING"  # Observation -> Encounter
    INDICATES = "INDICATES"  # Observation -> Condition
    
    # Temporal relationships
    FOLLOWED_BY = "FOLLOWED_BY"  # Temporal sequence
    CONCURRENT_WITH = "CONCURRENT_WITH"  # Simultaneous events
    CAUSED_BY = "CAUSED_BY"  # Causal relationship
    
    # Organizational relationships
    TREATED_AT = "TREATED_AT"  # Encounter -> Organization
    TREATED_BY = "TREATED_BY"  # Encounter -> Practitioner

    # Open-loop diagnostic & referral closure relationships
    ADVISED_INVESTIGATION = "ADVISED_INVESTIGATION"  # Patient -> InvestigationOrder
    FULFILLED_BY = "FULFILLED_BY"  # InvestigationOrder -> Observation/DiagnosticReport


# Graph schema definition
GRAPH_SCHEMA = {
    "nodes": {
        NodeType.PATIENT: {
            "required_props": ["patient_id", "tenant_id"],
            "indexed_props": ["patient_id", "tenant_id"],
            "unique_constraint": ["patient_id", "tenant_id"]
        },
        NodeType.CONDITION: {
            "required_props": ["condition_id", "tenant_id", "name"],
            "indexed_props": ["condition_id", "tenant_id", "code", "system"],
            "unique_constraint": ["condition_id", "tenant_id"]
        },
        NodeType.MEDICATION: {
            "required_props": ["medication_id", "tenant_id", "name"],
            "indexed_props": ["medication_id", "tenant_id", "code", "system"],
            "unique_constraint": ["medication_id", "tenant_id"]
        },
        NodeType.PROCEDURE: {
            "required_props": ["procedure_id", "tenant_id", "name"],
            "indexed_props": ["procedure_id", "tenant_id", "code", "system"],
            "unique_constraint": ["procedure_id", "tenant_id"]
        },
        NodeType.OBSERVATION: {
            "required_props": ["observation_id", "tenant_id", "name"],
            "indexed_props": ["observation_id", "tenant_id", "code"],
            "unique_constraint": ["observation_id", "tenant_id"]
        },
        NodeType.ENCOUNTER: {
            "required_props": ["encounter_id", "tenant_id"],
            "indexed_props": ["encounter_id", "tenant_id", "date"],
            "unique_constraint": ["encounter_id", "tenant_id"]
        },
        NodeType.ORGANIZATION: {
            "required_props": ["org_id", "tenant_id", "name"],
            "indexed_props": ["org_id", "tenant_id"],
            "unique_constraint": ["org_id", "tenant_id"]
        },
        NodeType.INVESTIGATION_ORDER: {
            "required_props": ["order_id", "tenant_id", "name"],
            "indexed_props": ["order_id", "tenant_id", "code", "status"],
            "unique_constraint": ["order_id", "tenant_id"]
        },
    },
    "relationships": {
        RelationshipType.HAS_CONDITION: {
            "from": NodeType.PATIENT,
            "to": NodeType.CONDITION,
            "required_props": ["onset_date"],
            "indexed_props": ["onset_date", "status"]
        },
        RelationshipType.TAKES_MEDICATION: {
            "from": NodeType.PATIENT,
            "to": NodeType.MEDICATION,
            "required_props": ["start_date"],
            "indexed_props": ["start_date", "status"]
        },
        RelationshipType.UNDERWENT_PROCEDURE: {
            "from": NodeType.PATIENT,
            "to": NodeType.PROCEDURE,
            "required_props": ["procedure_date"],
            "indexed_props": ["procedure_date"]
        },
        RelationshipType.HAS_OBSERVATION: {
            "from": NodeType.PATIENT,
            "to": NodeType.OBSERVATION,
            "required_props": ["observation_date"],
            "indexed_props": ["observation_date"]
        },
        RelationshipType.HAD_ENCOUNTER: {
            "from": NodeType.PATIENT,
            "to": NodeType.ENCOUNTER,
            "required_props": ["encounter_date"],
            "indexed_props": ["encounter_date"]
        },
        RelationshipType.TREATED_WITH: {
            "from": NodeType.CONDITION,
            "to": NodeType.MEDICATION,
            "required_props": [],
            "indexed_props": ["start_date"]
        },
        RelationshipType.PRESCRIBED_FOR: {
            "from": NodeType.MEDICATION,
            "to": NodeType.CONDITION,
            "required_props": [],
            "indexed_props": []
        },
        RelationshipType.INDICATES: {
            "from": NodeType.OBSERVATION,
            "to": NodeType.CONDITION,
            "required_props": [],
            "indexed_props": []
        },
        RelationshipType.ADVISED_INVESTIGATION: {
            "from": NodeType.PATIENT,
            "to": NodeType.INVESTIGATION_ORDER,
            "required_props": ["status"],
            "indexed_props": ["status", "risk_tier"]
        },
        RelationshipType.FULFILLED_BY: {
            "from": NodeType.INVESTIGATION_ORDER,
            "to": NodeType.OBSERVATION,
            "required_props": [],
            "indexed_props": ["fulfilled_at"]
        },
    }
}


def get_node_schema(node_type: NodeType) -> Dict:
    """Get schema definition for a node type."""
    return GRAPH_SCHEMA["nodes"].get(node_type, {})


def get_relationship_schema(rel_type: RelationshipType) -> Dict:
    """Get schema definition for a relationship type."""
    return GRAPH_SCHEMA["relationships"].get(rel_type, {})


def get_cypher_for_constraints() -> List[str]:
    """
    Generate Cypher queries to create constraints and indexes.
    
    Returns:
        List of Cypher CREATE CONSTRAINT/INDEX statements
    """
    queries = []
    
    # Create unique constraints for nodes
    for node_type, schema in GRAPH_SCHEMA["nodes"].items():
        if "unique_constraint" in schema:
            props = schema["unique_constraint"]
            constraint_name = f"unique_{node_type.value.lower()}_{'_'.join(props)}"
            prop_list = ", ".join([f"n.{p}" for p in props])
            
            query = f"""
            CREATE CONSTRAINT {constraint_name} IF NOT EXISTS
            FOR (n:{node_type.value})
            REQUIRE ({prop_list}) IS UNIQUE
            """
            queries.append(query)
    
    # Create indexes
    for node_type, schema in GRAPH_SCHEMA["nodes"].items():
        for prop in schema.get("indexed_props", []):
            index_name = f"index_{node_type.value.lower()}_{prop}"
            
            query = f"""
            CREATE INDEX {index_name} IF NOT EXISTS
            FOR (n:{node_type.value})
            ON (n.{prop})
            """
            queries.append(query)
    
    # Create relationship indexes
    for rel_type, schema in GRAPH_SCHEMA["relationships"].items():
        for prop in schema.get("indexed_props", []):
            index_name = f"index_{rel_type.value.lower()}_{prop}"
            
            query = f"""
            CREATE INDEX {index_name} IF NOT EXISTS
            FOR ()-[r:{rel_type.value}]-()
            ON (r.{prop})
            """
            queries.append(query)
    
    return queries
