"""Evaluation of saved DisputeOS runs against expected labels.

A separate package on purpose: the runtime (``disputeos``) never imports it, and the
package for remote runs does not contain it. It reads saved runs and changes none.
"""

EVALUATION_VERSION = "0.1.0"
EXPORT_VERSION = "1.1.0"  # Version of the JSON format for dashboards.
