"""Load JSON template from .sample file."""
import json
import re
import ast
from pathlib import Path
from typing import Any, Dict


def load_template_from_sample(sample_path: str = ".sample") -> Dict[str, Any]:
    """
    Load the JSON template from .sample file.
    Converts JavaScript object notation to Python dict.
    
    Args:
        sample_path: Path to the .sample file
        
    Returns:
        Dictionary representing the template structure
        
    Raises:
        FileNotFoundError: If .sample file doesn't exist
        ValueError: If template cannot be parsed
    """
    sample_file = Path(sample_path)
    
    if not sample_file.exists():
        raise FileNotFoundError(f"Template file not found: {sample_path}")
    
    content = sample_file.read_text(encoding="utf-8")
    
    # Extract the JavaScript object (between export const outputSchema = { and };)
    # Handle both with and without export
    pattern = r'(?:export\s+const\s+outputSchema\s*=\s*)?\{([\s\S]*)\};'
    match = re.search(pattern, content)
    
    if not match:
        raise ValueError(f"Could not parse template from {sample_path}")
    
    js_obj_str = "{" + match.group(1) + "}"
    
    # Convert JavaScript object to Python dict
    # Strategy: Convert JS syntax to Python syntax, then use ast.literal_eval
    # Replace JavaScript null with Python None
    py_obj_str = js_obj_str.replace("null", "None")
    py_obj_str = py_obj_str.replace("true", "True")
    py_obj_str = py_obj_str.replace("false", "False")
    
    # Try to parse as Python literal
    try:
        template = ast.literal_eval(py_obj_str)
    except (ValueError, SyntaxError):
        # Fallback: use eval with restricted context (less safe but necessary for complex objects)
        try:
            template = eval(py_obj_str, {"__builtins__": {}, "None": None, "True": True, "False": False}, {})
        except Exception as e:
            raise ValueError(f"Failed to parse template: {e}")
    
    # Validate it's a dict
    if not isinstance(template, dict):
        raise ValueError("Template must be a dictionary")
    
    return template


def get_default_template() -> Dict[str, Any]:
    """
    Get the default template structure (fallback if .sample is not available).
    This matches the structure from .sample file.
    """
    return {
        "source": None,
        "general": {
            "name": {"value": None},
            "internal_genics_name": {"value": None},
            "suppliers_trade_name": {"value": None},
            "supplier": {"value": None},
            "alternative_names": {"value": None},
            "chemical_family": {"value": None},
            "polymer_type": {"value": None},
            "generic_type": {"value": None},
            "filler": {"value": None},
            "filler_percent": {"value": None, "unit": None},
            "other_additives": {"value": None},
            "processing": {"value": None},
            "delivery_form": {"value": None},
            "regional_availability": {"value": None},
            "description": {"value": None},
            "application_space": {"value": None},
            "est_price": {"value": None, "unit": None},
            "avrg_carbon_footprint": {"value": None, "unit": None},
            "certifications_and_compliance": {"value": None}
        },
        "mechanical": {
            "tensile_modulus": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "stress_at_break": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "strain_at_break": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "flexural_modulus": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "flexural_strength": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "flexural_strain_at_flexural_strength": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "charpy_impact_strength_23c": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "charpy_impact_strength_minus_30c": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "charpy_notched_impact_strength_23c": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "charpy_notched_impact_strength_minus_30c": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "izod_impact_strength_23c": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "izod_impact_strength_minus_30c": {"value": None, "unit": None, "test_condition": None, "test_method": None}
        },
        "physical": {
            "density": {"value": None, "unit": None, "test_method": None},
            "humidity_absorption": {"value": None, "unit": None, "test_method": None},
            "water_absorption": {"value": None, "unit": None, "test_condition": None, "test_method": None}
        },
        "rheological": {
            "melt_volume_flow_rate_mvr": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "density_melt": {"value": None, "unit": None},
            "specific_heat_capacity_melt": {"value": None, "unit": None},
            "thermal_conductivity_melt": {"value": None, "unit": None},
            "molding_shrinkage_normal": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "molding_shrinkage_parallel": {"value": None, "unit": None, "test_condition": None, "test_method": None}
        },
        "processing": {
            "drying_temperature_circulating_air_dryer": {"value": None, "unit": None},
            "drying_time_circulating_air_dryer_min": {"value": None, "unit": None},
            "drying_time_circulating_air_dryer_max": {"value": None, "unit": None},
            "residual_moisture_content_min": {"value": None, "unit": None, "test_method": None},
            "residual_moisture_content_max": {"value": None, "unit": None, "test_method": None},
            "melt_temperature_min": {"value": None, "unit": None},
            "melt_temperature_max": {"value": None, "unit": None},
            "mold_temperature_min": {"value": None, "unit": None},
            "mold_temperature_max": {"value": None, "unit": None},
            "ejection_temperature": {"value": None, "unit": None},
            "permitted_residence_time_prt_min": {"value": None, "unit": None},
            "permitted_residence_time_prt_max": {"value": None, "unit": None}
        },
        "electrical": {
            "relative_permittivity_100hz": {"value": None, "test_condition": None, "test_method": None},
            "relative_permittivity_1mhz": {"value": None, "test_condition": None, "test_method": None},
            "dissipation_factor_100hz": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "dissipation_factor_1mhz": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "volume_resistivity": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "surface_resistivity": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "electric_strength": {"value": None, "unit": None, "test_method": None, "test_condition": None},
            "comparative_tracking_index_cti": {"value": None, "unit": None, "test_method": None},
            "comparative_tracking_index_cti_plc": {"value": None, "unit": None, "test_method": None}
        },
        "thermal": {
            "melting_temperature_10c_per_min": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "temp_of_deflection_under_load_1_80_mpa": {"value": None, "unit": None, "test_method": None},
            "temp_of_deflection_under_load_0_45_mpa": {"value": None, "unit": None, "test_method": None},
            "coeff_of_linear_therm_expansion_cte_parallel": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "coeff_of_linear_therm_expansion_cte_normal": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "vicat_softening_temperature": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "inherent_flame_resistance": {"value": None, "unit": None},
            "flame_retardant_fr_rating": {"value": None},
            "flame_rating_ul_94": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "burning_behavior_yellow_card_available": {"value": None},
            "burning_rate_thickness_1_mm": {"value": None, "unit": None, "test_method": None},
            "oxygen_index": {"value": None, "unit": None, "test_condition": None, "test_method": None},
            "glow_wire_flammability_index_gwfi": {"value": None, "unit": None, "test_condition": None, "test_method": None}
        },
        "chemical": {
            "hydrolysis_resistant_hr": {"value": None}
        }
    }

