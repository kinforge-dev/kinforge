"""Tests for utility modules."""

import pytest

from kinforge.utils.names import ns_join, validate_sdf_name
from kinforge.utils.ordering import sorted_items, stable_sort
from kinforge.utils.transforms import rpy_str, xyz_str

# ============================================================
# Test names.py
# ============================================================


class TestNsJoin:
    """Tests for ns_join function."""

    def test_with_namespace(self):
        assert ns_join("robot", "base") == "robot/base"

    def test_with_none_namespace(self):
        assert ns_join(None, "base") == "base"

    def test_with_empty_namespace(self):
        assert ns_join("", "base") == "base"

    def test_nested_namespace(self):
        assert ns_join("robot/arm", "link1") == "robot/arm/link1"


class TestValidateSdfName:
    """Tests for validate_sdf_name function."""

    def test_valid_names(self):
        """Test that valid names pass validation."""
        validate_sdf_name("base")
        validate_sdf_name("base_link")
        validate_sdf_name("robot-1")
        validate_sdf_name("robot.arm")
        validate_sdf_name("robot/arm/link1")
        validate_sdf_name("Link_123")

    def test_empty_name(self):
        """Test that empty names are rejected."""
        with pytest.raises(ValueError, match="name cannot be empty"):
            validate_sdf_name("")

    def test_invalid_characters(self):
        """Test that names with invalid characters are rejected."""
        with pytest.raises(ValueError, match="invalid characters"):
            validate_sdf_name("base link")  # space

        with pytest.raises(ValueError, match="invalid characters"):
            validate_sdf_name("base@link")  # @

        with pytest.raises(ValueError, match="invalid characters"):
            validate_sdf_name("base#link")  # #

        with pytest.raises(ValueError, match="invalid characters"):
            validate_sdf_name("base$link")  # $

    def test_whitespace(self):
        """Test that leading/trailing whitespace is rejected."""
        # Whitespace is caught by the regex check for invalid characters
        with pytest.raises(ValueError, match="invalid characters"):
            validate_sdf_name(" base")

        with pytest.raises(ValueError, match="invalid characters"):
            validate_sdf_name("base ")

        with pytest.raises(ValueError, match="invalid characters"):
            validate_sdf_name(" base ")

    def test_custom_context(self):
        """Test that custom context appears in error messages."""
        with pytest.raises(ValueError, match="Invalid joint name"):
            validate_sdf_name("bad name", context="joint name")
