"""
FHIR Service — MinIO Client

S3-compatible object storage for FHIR documents.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from io import BytesIO

from minio import Minio
from minio.error import S3Error

from app.config import settings

logger = logging.getLogger("ccip.fhir.minio")


class MinIOClient:
    """MinIO client for storing FHIR documents."""

    def __init__(self):
        self._client: Minio | None = None
        self._bucket_checked = False
        self.bucket = settings.MINIO_BUCKET

    @property
    def client(self) -> Minio:
        if self._client is None:
            self._client = Minio(
                settings.MINIO_ENDPOINT,
                access_key=settings.MINIO_ACCESS_KEY,
                secret_key=settings.MINIO_SECRET_KEY,
                secure=settings.MINIO_USE_SSL,
            )
        return self._client

    def _ensure_bucket(self):
        """Ensure the bucket exists."""
        if self._bucket_checked:
            return
        try:
            if not self.client.bucket_exists(self.bucket):
                self.client.make_bucket(self.bucket)
                logger.info(f"Created MinIO bucket: {self.bucket}")
            self._bucket_checked = True
        except S3Error as e:
            logger.error(f"Failed to create/check bucket: {e}")
            raise
    
    def upload_bundle(
        self,
        bundle_id: str,
        bundle_data: dict,
        metadata: dict | None = None
    ) -> str:
        """
        Upload a FHIR bundle to MinIO.
        
        Args:
            bundle_id: Unique bundle identifier
            bundle_data: FHIR bundle JSON
            metadata: Optional metadata tags
        
        Returns:
            str: Object path in MinIO
        """
        # Generate object name with timestamp
        timestamp = datetime.utcnow().strftime("%Y/%m/%d")
        object_name = f"bundles/{timestamp}/{bundle_id}.json"
        
        # Convert to JSON bytes
        bundle_json = json.dumps(bundle_data, indent=2)
        bundle_bytes = bundle_json.encode("utf-8")
        bundle_stream = BytesIO(bundle_bytes)
        
        try:
            self._ensure_bucket()
            # Upload to MinIO
            self.client.put_object(
                self.bucket,
                object_name,
                bundle_stream,
                length=len(bundle_bytes),
                content_type="application/fhir+json",
                metadata=metadata or {},
            )
            logger.info(f"Uploaded bundle to MinIO: {object_name}")
            return object_name
        except S3Error as e:
            logger.error(f"Failed to upload bundle to MinIO: {e}")
            raise

    def upload_document(
        self,
        document_id: str,
        filename: str,
        file_bytes: bytes,
        content_type: str,
        metadata: dict | None = None,
    ) -> str:
        """Upload a raw healthcare document (PDF, image, HL7, XML, CSV, DICOM, etc.) to MinIO."""
        timestamp = datetime.utcnow().strftime("%Y/%m/%d")
        safe_name = filename.replace("/", "_").replace("\\", "_")
        object_name = f"documents/{timestamp}/{document_id}/{safe_name}"
        stream = BytesIO(file_bytes)
        try:
            self._ensure_bucket()
            self.client.put_object(
                self.bucket,
                object_name,
                stream,
                length=len(file_bytes),
                content_type=content_type or "application/octet-stream",
                metadata=metadata or {},
            )
            logger.info(f"Uploaded document to MinIO: {object_name}")
            return object_name
        except S3Error as e:
            logger.error(f"Failed to upload document to MinIO: {e}")
            raise
    
    def get_bundle(self, object_path: str) -> dict:
        """
        Retrieve a FHIR bundle from MinIO.
        
        Args:
            object_path: Object path in MinIO
        
        Returns:
            dict: FHIR bundle JSON
        """
        try:
            response = self.client.get_object(self.bucket, object_path)
            bundle_data = json.loads(response.read())
            response.close()
            response.release_conn()
            return bundle_data
        except S3Error as e:
            logger.error(f"Failed to retrieve bundle from MinIO: {e}")
            raise
    
    def get_object_bytes(self, object_path: str) -> bytes:
        """Retrieve raw document bytes from MinIO."""
        try:
            response = self.client.get_object(self.bucket, object_path)
            data = response.read()
            response.close()
            response.release_conn()
            return data
        except S3Error as e:
            logger.error(f"Failed to retrieve document bytes from MinIO: {e}")
            raise

    def delete_bundle(self, object_path: str):
        """Delete a bundle from MinIO."""
        try:
            self.client.remove_object(self.bucket, object_path)
            logger.info(f"Deleted bundle from MinIO: {object_path}")
        except S3Error as e:
            logger.error(f"Failed to delete bundle from MinIO: {e}")
            raise
    
    def bundle_exists(self, object_path: str) -> bool:
        """Check if a bundle exists in MinIO."""
        try:
            self.client.stat_object(self.bucket, object_path)
            return True
        except S3Error:
            return False


# Singleton instance
minio_client = MinIOClient()
