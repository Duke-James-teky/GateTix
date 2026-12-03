# Shared request-body override for the admin artwork PUT so the OpenAPI schema
# matches what clients should send and FastAPI can parse it cleanly.
from __future__ import annotations

artwork_request_body_extra = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["update"],
                    "properties": {
                        "update": {
                            "type": "object",
                            "properties": {
                                "poster_url": {
                                    "type": "string",
                                    "maxLength": 512,
                                },
                                "poster_credit": {
                                    "type": "string",
                                    "maxLength": 255,
                                },
                                "flyer_is_official": {
                                    "type": "boolean",
                                },
                                "verification_status": {
                                    "type": "string",
                                    "enum": [
                                        "verified",
                                        "checked",
                                        "needs_verification",
                                        "unverified",
                                    ],
                                },
                            },
                        },
                        "file": {
                            "type": "string",
                            "format": "binary",
                            "description": "Optional artwork image",
    
                        },
                    },
                },
                "encoding": {
                    "update": {
                        "style": "form",
                        "contentType": "application/json",
                        "headers": {
                            "update": {
                                "description": "Nested artwork/verification metadata as JSON",
                            }
                        },
                    },
                    "file": {
                        "style": "form",
                        "contentType": "application/octet-stream",
                        "headers": {
                            "file": {
                                "description": "Optional artwork image file",
                            }
                        },
                    },
                    "file": {
                        "style": "form",
                        "contentType": "application/octet-stream",
                    },
                },
            },
        },
    },
}
