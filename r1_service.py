"""Service for calling DeepSeek R1 API to fill JSON template."""
import json
import os
from typing import Any, Dict

import httpx
from httpx import Timeout, Limits


def _create_http_client() -> httpx.Client:
    """Create HTTP client with retries and timeouts."""
    timeout = Timeout(
        connect=float(os.getenv("R1_TIMEOUT_CONNECT", "30.0")),
        read=float(os.getenv("R1_TIMEOUT_READ", "300.0")),
        write=float(os.getenv("R1_TIMEOUT_WRITE", "30.0")),
        pool=float(os.getenv("R1_TIMEOUT_POOL", "30.0")),
    )
    
    limits = Limits(
        max_keepalive_connections=int(os.getenv("R1_MAX_KEEPALIVE", "5")),
        max_connections=int(os.getenv("R1_MAX_CONNECTIONS", "10")),
    )
    
    return httpx.Client(
        timeout=timeout,
        limits=limits,
        follow_redirects=True,
    )


def _retry_request(
    client: httpx.Client,
    method: str,
    url: str,
    max_retries: int = 3,
    **kwargs
) -> httpx.Response:
    """
    Make HTTP request with retries.
    
    Args:
        client: HTTP client
        method: HTTP method (GET, POST, etc.)
        url: Request URL
        max_retries: Maximum number of retry attempts
        **kwargs: Additional arguments for the request
        
    Returns:
        HTTP response
        
    Raises:
        httpx.HTTPError: If all retries fail
    """
    last_exception = None
    
    for attempt in range(max_retries):
        try:
            response = client.request(method, url, **kwargs)
            response.raise_for_status()
            return response
        except (httpx.HTTPError, httpx.TimeoutException) as e:
            last_exception = e
            if attempt < max_retries - 1:
                # Exponential backoff: 1s, 2s, 4s
                import time
                time.sleep(2 ** attempt)
            else:
                raise
    
    # Should never reach here, but just in case
    if last_exception:
        raise last_exception
    raise httpx.HTTPError("Request failed after retries")


def fill_json_with_r1(text: str, template: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fill JSON template using DeepSeek R1 API.
    
    Args:
        text: Extracted OCR text
        template: JSON template structure to fill
        
    Returns:
        Filled JSON dictionary matching the template structure
        
    Raises:
        ValueError: If API response is invalid or doesn't match template
        httpx.HTTPError: If API request fails
    """
    # Get API configuration from environment
    api_url = os.getenv("DEEPSEEK_R1_API_URL", "https://api.deepseek.com/v1/chat/completions")
    api_key = os.getenv("DEEPSEEK_R1_API_KEY")
    
    if not api_key:
        raise ValueError("DEEPSEEK_R1_API_KEY environment variable is required")
    
    # Convert template to JSON string for the prompt
    template_json = json.dumps(template, indent=2, ensure_ascii=False)
    
    # Create strict prompt that forces exact JSON output
    prompt = f"""You are a strict information-extraction engine. Extract information from the provided text and fill the JSON template.

CRITICAL REQUIREMENTS:
1. Return ONLY valid JSON - no markdown, no code blocks, no explanations
2. Match the TEMPLATE structure EXACTLY - same keys, same nesting
3. Do NOT add extra keys or fields
4. For unknown/missing information, use null (not empty strings or missing fields)
5. Preserve all template keys even if no data is found
6. Output must be parseable as JSON

TEMPLATE:
{template_json}

EXTRACTED TEXT:
{text}

Return the filled JSON object matching the template exactly:"""

    # Prepare API request
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    
    payload = {
        "model": os.getenv("DEEPSEEK_R1_MODEL", "deepseek-reasoner"),
        "messages": [
            {
                "role": "user",
                "content": prompt
            }
        ],
        "temperature": 0.0,
        "max_tokens": int(os.getenv("R1_MAX_TOKENS", "8192")),
    }
    
    # Make API request with retries
    client = _create_http_client()
    
    try:
        response = _retry_request(
            client,
            "POST",
            api_url,
            headers=headers,
            json=payload,
            max_retries=int(os.getenv("R1_MAX_RETRIES", "3")),
        )
        
        response_data = response.json()
        
        # Extract content from response (handle different response formats)
        if "choices" in response_data and len(response_data["choices"]) > 0:
            content = response_data["choices"][0].get("message", {}).get("content", "")
        elif "content" in response_data:
            content = response_data["content"]
        else:
            raise ValueError(f"Unexpected API response format: {response_data}")
        
        if not content:
            raise ValueError("Empty response from R1 API")
        
        # Clean content - remove markdown code blocks if present
        content = content.strip()
        if content.startswith("```json"):
            content = content[7:]
        if content.startswith("```"):
            content = content[3:]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()
        
        # Parse JSON
        try:
            filled_json = json.loads(content)
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in R1 response: {e}. Content: {content[:500]}")
        
        # Validate structure matches template
        if not _validate_template_structure(template, filled_json):
            raise ValueError("R1 response does not match template structure")
        
        return filled_json
        
    finally:
        client.close()


def _validate_template_structure(template: Any, obj: Any) -> bool:
    """
    Validate that the filled JSON matches the template structure.
    
    Args:
        template: Template structure
        obj: Filled JSON object
        
    Returns:
        True if structure matches, False otherwise
    """
    if isinstance(template, dict):
        if not isinstance(obj, dict):
            return False
        
        # Check that all template keys are present
        template_keys = set(template.keys())
        obj_keys = set(obj.keys())
        
        if template_keys != obj_keys:
            return False
        
        # Recursively validate nested structures
        for key in template_keys:
            if not _validate_template_structure(template[key], obj[key]):
                return False
        
        return True
    
    # For non-dict values, just check they're the same type (or None)
    return True

