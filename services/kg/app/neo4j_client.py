"""
Knowledge Graph Service — Neo4j Client

Async Neo4j driver wrapper for graph operations.
"""

from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from neo4j import AsyncGraphDatabase, AsyncDriver, AsyncSession as Neo4jSession
from neo4j.exceptions import Neo4jError

from app.config import settings
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class Neo4jClient:
    """
    Async Neo4j client for graph operations.
    
    Manages connection lifecycle and provides convenience methods
    for common graph operations.
    """
    
    def __init__(self):
        self.driver: Optional[AsyncDriver] = None
        self.uri = settings.NEO4J_URI
        self.auth = (settings.NEO4J_USER, settings.NEO4J_PASSWORD)
        self.database = settings.NEO4J_DATABASE
    
    async def connect(self):
        """Establish connection to Neo4j."""
        if self.driver is None:
            try:
                self.driver = AsyncGraphDatabase.driver(
                    self.uri,
                    auth=self.auth,
                    max_connection_lifetime=3600,
                    max_connection_pool_size=50,
                    connection_acquisition_timeout=60
                )
                # Verify connectivity
                await self.driver.verify_connectivity()
                logger.info(f"Connected to Neo4j at {self.uri}")
            except Exception as e:
                logger.error(f"Failed to connect to Neo4j: {e}")
                raise
    
    async def close(self):
        """Close Neo4j connection."""
        if self.driver:
            await self.driver.close()
            self.driver = None
            logger.info("Neo4j connection closed")
    
    async def execute_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        database: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Execute a Cypher query and return results.
        
        Args:
            query: Cypher query string
            parameters: Query parameters
            database: Database name (defaults to configured database)
        
        Returns:
            List of result records as dictionaries
        """
        if not self.driver:
            await self.connect()
        
        db = database or self.database
        
        async with self.driver.session(database=db) as session:
            try:
                result = await session.run(query, parameters or {})
                records = await result.data()
                return records
            except Neo4jError as e:
                logger.error(f"Neo4j query failed: {e}")
                raise
    
    async def execute_write(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        database: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Execute a write query (CREATE, MERGE, SET, DELETE).
        
        Returns:
            Summary statistics (nodes_created, relationships_created, etc.)
        """
        if not self.driver:
            await self.connect()
        
        db = database or self.database
        
        async with self.driver.session(database=db) as session:
            try:
                result = await session.run(query, parameters or {})
                summary = await result.consume()
                
                return {
                    "nodes_created": summary.counters.nodes_created,
                    "nodes_deleted": summary.counters.nodes_deleted,
                    "relationships_created": summary.counters.relationships_created,
                    "relationships_deleted": summary.counters.relationships_deleted,
                    "properties_set": summary.counters.properties_set,
                    "labels_added": summary.counters.labels_added,
                }
            except Neo4jError as e:
                logger.error(f"Neo4j write query failed: {e}")
                raise
    
    async def create_node(
        self,
        labels: List[str],
        properties: Dict[str, Any],
        merge_on: Optional[List[str]] = None
    ) -> str:
        """
        Create or merge a node.
        
        Args:
            labels: Node labels (e.g., ["Patient", "Person"])
            properties: Node properties
            merge_on: Properties to use for MERGE (prevents duplicates)
        
        Returns:
            Node ID
        """
        label_str = ":".join(labels)
        
        if merge_on:
            # MERGE on specific properties
            merge_props = {k: properties[k] for k in merge_on if k in properties}
            merge_clause = ", ".join([f"{k}: ${k}" for k in merge_props.keys()])
            
            query = f"""
            MERGE (n:{label_str} {{{merge_clause}}})
            ON CREATE SET n += $props, n.created_at = datetime()
            ON MATCH SET n += $props, n.updated_at = datetime()
            RETURN elementId(n) as id
            """
            
            params = {**merge_props, "props": properties}
        else:
            # Create new node
            query = f"""
            CREATE (n:{label_str})
            SET n = $props, n.created_at = datetime()
            RETURN elementId(n) as id
            """
            params = {"props": properties}
        
        result = await self.execute_query(query, params)
        return result[0]["id"] if result else None
    
    async def create_relationship(
        self,
        from_id: str,
        to_id: str,
        rel_type: str,
        properties: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Create a relationship between two nodes.
        
        Args:
            from_id: Source node element ID
            to_id: Target node element ID
            rel_type: Relationship type (e.g., "HAS_CONDITION")
            properties: Relationship properties
        
        Returns:
            Relationship ID
        """
        query = f"""
        MATCH (a), (b)
        WHERE elementId(a) = $from_id AND elementId(b) = $to_id
        CREATE (a)-[r:{rel_type}]->(b)
        SET r = $props, r.created_at = datetime()
        RETURN elementId(r) as id
        """
        
        params = {
            "from_id": from_id,
            "to_id": to_id,
            "props": properties or {}
        }
        
        result = await self.execute_query(query, params)
        return result[0]["id"] if result else None
    
    async def find_nodes(
        self,
        labels: Optional[List[str]] = None,
        properties: Optional[Dict[str, Any]] = None,
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        """
        Find nodes by labels and/or properties.
        
        Args:
            labels: Node labels to filter by
            properties: Property filters
            limit: Maximum number of results
        
        Returns:
            List of matching nodes
        """
        label_clause = ":" + ":".join(labels) if labels else ""
        
        where_clauses = []
        if properties:
            for key, value in properties.items():
                where_clauses.append(f"n.{key} = ${key}")
        
        where_str = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""
        
        query = f"""
        MATCH (n{label_clause})
        {where_str}
        RETURN n
        LIMIT $limit
        """
        
        params = {**(properties or {}), "limit": limit}
        
        result = await self.execute_query(query, params)
        return [record["n"] for record in result]
    
    async def get_node_by_id(self, node_id: str) -> Optional[Dict[str, Any]]:
        """Get a node by its element ID."""
        query = """
        MATCH (n)
        WHERE elementId(n) = $node_id
        RETURN n
        """
        
        result = await self.execute_query(query, {"node_id": node_id})
        return result[0]["n"] if result else None
    
    async def delete_node(self, node_id: str, detach: bool = True) -> bool:
        """
        Delete a node.
        
        Args:
            node_id: Node element ID
            detach: If True, delete relationships first
        
        Returns:
            True if deleted
        """
        detach_clause = "DETACH " if detach else ""
        
        query = f"""
        MATCH (n)
        WHERE elementId(n) = $node_id
        {detach_clause}DELETE n
        """
        
        await self.execute_write(query, {"node_id": node_id})
        return True
    
    async def get_relationships(
        self,
        node_id: str,
        direction: str = "both",
        rel_types: Optional[List[str]] = None,
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        """
        Get relationships for a node.
        
        Args:
            node_id: Node element ID
            direction: "outgoing", "incoming", or "both"
            rel_types: Filter by relationship types
            limit: Maximum results
        
        Returns:
            List of relationships with connected nodes
        """
        if direction == "outgoing":
            pattern = "(n)-[r]->(m)"
        elif direction == "incoming":
            pattern = "(n)<-[r]-(m)"
        else:
            pattern = "(n)-[r]-(m)"
        
        type_filter = ""
        if rel_types:
            type_filter = ":" + "|:".join(rel_types)
        
        query = f"""
        MATCH {pattern}
        WHERE elementId(n) = $node_id
        RETURN r, m
        LIMIT $limit
        """
        
        result = await self.execute_query(query, {"node_id": node_id, "limit": limit})
        return result
    
    async def traverse_graph(
        self,
        start_node_id: str,
        max_depth: int = 3,
        rel_types: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Traverse graph from a starting node.
        
        Returns:
            Graph structure with nodes and relationships
        """
        type_filter = ""
        if rel_types:
            type_filter = ":" + "|:".join(rel_types)
        
        query = f"""
        MATCH path = (start)-[r{type_filter}*1..{max_depth}]-(connected)
        WHERE elementId(start) = $start_id
        WITH collect(path) AS paths
        UNWIND paths AS p
        UNWIND nodes(p) AS n
        WITH paths, collect(DISTINCT {{id: elementId(n), labels: labels(n), properties: properties(n)}}) AS nodes
        UNWIND paths AS p
        UNWIND relationships(p) AS rel
        WITH nodes, collect(DISTINCT {{id: elementId(rel), type: type(rel), start: elementId(startNode(rel)), end: elementId(endNode(rel)), properties: properties(rel)}}) AS relationships
        RETURN nodes, relationships
        """

        result = await self.execute_query(query, {"start_id": start_node_id})
        if not result:
            return {"nodes": [], "relationships": []}

        def _clean_props(props: Dict[str, Any]) -> Dict[str, Any]:
            return {
                k: (v if isinstance(v, (str, int, float, bool, type(None), list, dict)) else str(v))
                for k, v in (props or {}).items()
            }

        nodes = [
            {**n, "properties": _clean_props(n.get("properties", {}))}
            for n in result[0].get("nodes", [])
        ]
        relationships = [
            {**rel, "properties": _clean_props(rel.get("properties", {}))}
            for rel in result[0].get("relationships", [])
        ]
        return {"nodes": nodes, "relationships": relationships}
    
    async def execute_cypher(self, cypher: str, params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """
        Execute arbitrary Cypher query.
        
        Use with caution - prefer typed methods above.
        """
        return await self.execute_query(cypher, params)


# Global client instance
neo4j_client = Neo4jClient()


async def get_neo4j() -> Neo4jClient:
    """Dependency for FastAPI routes."""
    if not neo4j_client.driver:
        await neo4j_client.connect()
    return neo4j_client
