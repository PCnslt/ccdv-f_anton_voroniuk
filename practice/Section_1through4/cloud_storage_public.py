import os
from urllib.parse import quote
from typing import Optional, Dict, Any
import requests
from dotenv import load_dotenv

load_dotenv()


class PublicCloudStorageClient:
    """Wrapper for Google Cloud Storage JSON API (v1) public read endpoints."""

    BASE_URL = "https://storage.googleapis.com/storage/v1"

    def __init__(self, api_key: Optional[str] = None):
        # API key is optional for truly public buckets, but passing it prevents strict rate limits
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")

    def _base_params(self, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        params: Dict[str, Any] = {}
        if self.api_key:
            params["key"] = self.api_key
        if extra:
            params.update({k: v for k, v in extra.items() if v is not None})
        return params

    def get_bucket_metadata(
        self, bucket_name: str, projection: str = "noAcl"
    ) -> Dict[str, Any]:
        """GET /b/{bucket} - Retrieves metadata for a public bucket."""
        url = f"{self.BASE_URL}/b/{bucket_name}"
        params = self._base_params({"projection": projection})
        response = requests.get(url, params=params, timeout=15)
        response.raise_for_status()
        return response.json()

    def list_objects(
        self,
        bucket_name: str,
        prefix: Optional[str] = None,
        delimiter: Optional[str] = None,
        max_results: int = 1000,
        page_token: Optional[str] = None,
        versions: bool = False,
    ) -> Dict[str, Any]:
        """GET /b/{bucket}/o - Lists files/objects in a public bucket."""
        url = f"{self.BASE_URL}/b/{bucket_name}/o"
        params = self._base_params(
            {
                "prefix": prefix,
                "delimiter": delimiter,
                "maxResults": max_results,
                "pageToken": page_token,
                "versions": versions,
            }
        )
        response = requests.get(url, params=params, timeout=15)
        response.raise_for_status()
        return response.json()

    def get_object_metadata(
        self,
        bucket_name: str,
        object_name: str,
        generation: Optional[str] = None,
        fields: Optional[str] = None,
    ) -> Dict[str, Any]:
        """GET /b/{bucket}/o/{object} - Gets size, updated date, content-type, etc."""
        encoded_name = quote(object_name, safe="")
        url = f"{self.BASE_URL}/b/{bucket_name}/o/{encoded_name}"
        params = self._base_params({"generation": generation, "fields": fields})
        response = requests.get(url, params=params, timeout=15)
        response.raise_for_status()
        return response.json()

    def download_object(
        self,
        bucket_name: str,
        object_name: str,
        destination_path: str,
        generation: Optional[str] = None,
    ) -> str:
        """GET /b/{bucket}/o/{object}?alt=media - Streams and saves raw file bytes."""
        encoded_name = quote(object_name, safe="")
        url = f"{self.BASE_URL}/b/{bucket_name}/o/{encoded_name}"
        params = self._base_params({"alt": "media", "generation": generation})

        with requests.get(url, params=params, stream=True, timeout=60) as response:
            response.raise_for_status()
            with open(destination_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
        return destination_path

    def get_object_bytes(self, bucket_name: str, object_name: str) -> bytes:
        """GET /b/{bucket}/o/{object}?alt=media - Returns raw file bytes in memory."""
        encoded_name = quote(object_name, safe="")
        url = f"{self.BASE_URL}/b/{bucket_name}/o/{encoded_name}"
        params = self._base_params({"alt": "media"})
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        return response.content


if __name__ == "__main__":
    gcs = PublicCloudStorageClient()
    # Example using Google's public Landsat data bucket
    files = gcs.list_objects("gcp-public-data-landsat", max_results=5)
    for item in files.get("items", []):
        print(item["name"], "-", item["size"], "bytes")
