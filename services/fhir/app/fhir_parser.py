"""
FHIR Service — FHIR Parser and Validator

Validates and parses FHIR R4 resources using fhir.resources library.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fhir.resources.bundle import Bundle
from fhir.resources.patient import Patient
from fhir.resources.encounter import Encounter
from fhir.resources.condition import Condition
from fhir.resources.observation import Observation
from fhir.resources.medicationstatement import MedicationStatement
from fhir.resources.procedure import Procedure
from fhir.resources.diagnosticreport import DiagnosticReport
from fhir.resources.documentreference import DocumentReference
from pydantic import ValidationError

logger = logging.getLogger("ccip.fhir.parser")


# Supported FHIR resource types
SUPPORTED_RESOURCE_TYPES = {
    "Patient": Patient,
    "Encounter": Encounter,
    "Condition": Condition,
    "Observation": Observation,
    "MedicationStatement": MedicationStatement,
    "Procedure": Procedure,
    "DiagnosticReport": DiagnosticReport,
    "DocumentReference": DocumentReference,
}


class FHIRParser:
    """Parser and validator for FHIR R4 resources."""
    
    @staticmethod
    def validate_bundle(bundle_data: dict) -> tuple[bool, list[str]]:
        """
        Validate a FHIR Bundle.
        
        Args:
            bundle_data: FHIR Bundle JSON
        
        Returns:
            tuple: (is_valid, list_of_errors)
        """
        try:
            bundle = Bundle(**bundle_data)
            return True, []
        except ValidationError as e:
            errors = [f"{err['loc']}: {err['msg']}" for err in e.errors()]
            logger.warning(f"Bundle validation failed: {errors}")
            return False, errors
        except Exception as e:
            logger.error(f"Bundle validation error: {e}")
            return False, [str(e)]
    
    @staticmethod
    def validate_resource(resource_data: dict) -> tuple[bool, list[str], str | None]:
        """
        Validate a FHIR resource.
        
        Args:
            resource_data: FHIR resource JSON
        
        Returns:
            tuple: (is_valid, list_of_errors, resource_type)
        """
        resource_type = resource_data.get("resourceType")
        
        if not resource_type:
            return False, ["Missing resourceType"], None
        
        if resource_type not in SUPPORTED_RESOURCE_TYPES:
            return False, [f"Unsupported resource type: {resource_type}"], resource_type
        
        try:
            resource_class = SUPPORTED_RESOURCE_TYPES[resource_type]
            resource_class(**resource_data)
            return True, [], resource_type
        except ValidationError as e:
            errors = [f"{err['loc']}: {err['msg']}" for err in e.errors()]
            logger.warning(f"Resource validation failed ({resource_type}): {errors}")
            return False, errors, resource_type
        except Exception as e:
            logger.error(f"Resource validation error ({resource_type}): {e}")
            return False, [str(e)], resource_type
    
    @staticmethod
    def extract_bundle_resources(bundle_data: dict) -> list[dict]:
        """
        Extract individual resources from a FHIR Bundle.
        
        Args:
            bundle_data: FHIR Bundle JSON
        
        Returns:
            list: List of FHIR resource dictionaries
        """
        try:
            bundle = Bundle(**bundle_data)
            resources = []
            
            if bundle.entry:
                for entry in bundle.entry:
                    if entry.resource:
                        # Convert resource to JSON-serializable dict (dates/datetimes as ISO strings)
                        resource_dict = json.loads(entry.resource.json(exclude_none=True))
                        resources.append(resource_dict)
            
            logger.info(f"Extracted {len(resources)} resources from bundle")
            return resources
        except Exception as e:
            logger.error(f"Failed to extract resources from bundle: {e}")
            return []
    
    @staticmethod
    def extract_patient_reference(resource_data: dict) -> str | None:
        """
        Extract patient reference from a FHIR resource.
        
        Args:
            resource_data: FHIR resource JSON
        
        Returns:
            str | None: Patient ID if found
        """
        resource_type = resource_data.get("resourceType")
        
        # Direct patient reference in subject field
        subject = resource_data.get("subject")
        if subject and isinstance(subject, dict):
            reference = subject.get("reference", "")
            if reference.startswith("Patient/"):
                return reference.split("/")[1]
        
        # For Patient resources, use the resource ID
        if resource_type == "Patient":
            return resource_data.get("id")
        
        # Check other common fields
        patient = resource_data.get("patient")
        if patient and isinstance(patient, dict):
            reference = patient.get("reference", "")
            if reference.startswith("Patient/"):
                return reference.split("/")[1]
        
        return None
    
    @staticmethod
    def extract_organization_reference(resource_data: dict) -> str | None:
        """
        Extract organization reference from a FHIR resource.
        
        Args:
            resource_data: FHIR resource JSON
        
        Returns:
            str | None: Organization ID if found
        """
        # Check custodian (common in DocumentReference)
        custodian = resource_data.get("custodian")
        if custodian and isinstance(custodian, dict):
            reference = custodian.get("reference", "")
            if reference.startswith("Organization/"):
                return reference.split("/")[1]
        
        # Check performer (common in DiagnosticReport, Procedure)
        performer = resource_data.get("performer")
        if performer and isinstance(performer, list) and len(performer) > 0:
            reference = performer[0].get("reference", "")
            if reference.startswith("Organization/"):
                return reference.split("/")[1]
        
        # Check managingOrganization (in Patient)
        managing_org = resource_data.get("managingOrganization")
        if managing_org and isinstance(managing_org, dict):
            reference = managing_org.get("reference", "")
            if reference.startswith("Organization/"):
                return reference.split("/")[1]
        
        return None
    
    @staticmethod
    def extract_metadata(resource_data: dict) -> dict[str, Any]:
        """
        Extract useful metadata from a FHIR resource.
        
        Args:
            resource_data: FHIR resource JSON
        
        Returns:
            dict: Extracted metadata
        """
        metadata = {}
        
        # Meta field
        meta = resource_data.get("meta", {})
        if meta:
            metadata["last_updated"] = meta.get("lastUpdated")
            metadata["version_id"] = meta.get("versionId")
            metadata["source"] = meta.get("source")
        
        # Identifier
        identifiers = resource_data.get("identifier", [])
        if identifiers:
            metadata["identifiers"] = identifiers
        
        # Code (for Condition, Observation, etc.)
        code = resource_data.get("code")
        if code:
            metadata["code"] = code
        
        # Status
        status = resource_data.get("status")
        if status:
            metadata["resource_status"] = status
        
        return metadata


# Singleton instance
fhir_parser = FHIRParser()
