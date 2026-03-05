from __future__ import annotations

import json
import urllib.request
from typing import Any, Dict

Schema = Dict[str, Any]

SCHEMA_TEMPLATE: Schema = {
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
        "certifications_and_compliance": {"value": None},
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
        "izod_impact_strength_minus_30c": {"value": None, "unit": None, "test_condition": None, "test_method": None},
    },
    "physical": {
        "density": {"value": None, "unit": None, "test_method": None},
        "humidity_absorption": {"value": None, "unit": None, "test_method": None},
        "water_absorption": {"value": None, "unit": None, "test_condition": None, "test_method": None},
    },
    "rheological": {
        "melt_volume_flow_rate_mvr": {"value": None, "unit": None, "test_condition": None, "test_method": None},
        "density_melt": {"value": None, "unit": None},
        "specific_heat_capacity_melt": {"value": None, "unit": None},
        "thermal_conductivity_melt": {"value": None, "unit": None},
        "molding_shrinkage_normal": {"value": None, "unit": None, "test_condition": None, "test_method": None},
        "molding_shrinkage_parallel": {"value": None, "unit": None, "test_condition": None, "test_method": None},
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
        "permitted_residence_time_prt_max": {"value": None, "unit": None},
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
        "comparative_tracking_index_cti_plc": {"value": None, "unit": None, "test_method": None},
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
        "glow_wire_flammability_index_gwfi": {"value": None, "unit": None, "test_condition": None, "test_method": None},
    },
    "chemical": {"hydrolysis_resistant_hr": {"value": None}},
}


def _same_shape(template: Any, obj: Any) -> bool:
    if isinstance(template, dict):
        return isinstance(obj, dict) and set(template) == set(obj) and all(_same_shape(template[k], obj[k]) for k in template)
    return True


def ollama_chat(model: str, prompt: str) -> str:
    url = "http://localhost:11434/api/chat"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "options": {"temperature": 0},
        "stream": False,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    # with urllib.request.urlopen(req, timeout=300) as resp:
    #     out = json.loads(resp.read().decode("utf-8"))
    # return out["message"]["content"]
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        return out["message"]["content"]
    except urllib.error.HTTPError as e:
        # Read error response body for more details
        error_body = e.read().decode("utf-8") if e.fp else "No error details"
        raise RuntimeError(f"Ollama API error {e.code}: {e.reason}. Details: {error_body}")
    except Exception as e:
        raise RuntimeError(f"Failed to communicate with Ollama: {e}")


def fill_json_from_text(text: str) -> Schema:
    template_json = json.dumps(SCHEMA_TEMPLATE, indent=2, ensure_ascii=False)

#     prompt = f"""
# You are a strict information-extraction engine.
# Return ONLY a JSON object matching TEMPLATE exactly (same keys & nesting).
# If not explicitly present, output null. Do not guess.

# TEMPLATE:
# {template_json}

# CHUNK_TEXT:
# {text}
# """.strip()

    prompt = f""" please analyse these text mentioned below and make a summary out of it.
    here is the text : {text}
    """

    # prompt = f""" hello deepseek! who is virat kholi? """

    # content = ollama_chat("deepseek-r1:7b", prompt)
    content = ollama_chat("deepseek-r1:latest", prompt)
    # out = json.loads(content)
    print(content)

    # if not _same_shape(SCHEMA_TEMPLATE, out):
    #     raise ValueError("Model output does not match TEMPLATE structure exactly.")

    return content

if __name__ == "__main__":
    sample_text = r"""

Source: `AKROLEN PP-GFM 25-15 - Supplier.pdf`


---

## Page 1

AKROLEN®  
PP GFM 25/15 black (1415)  

PP (GF25+M15)  

AKROLEN® PP GFM 25/15 black (1415) is a 25% glass fibre reinforced, 15% mineral-filled polypropylene with good surface and dimensional stability.  

Features  
surface modified  

Properties  

| Modulus    | Strength  | Impact  |
|---|---|---|
| 6.500 MPa    | Na    | 45 kJ/m² |

---

**Mechanical Properties**  

| Tensile modulus ISO 527-2 | 1 mm/min | d.a.m. | 6500 MPa |
|---|---|---|---|
| Tensile stress at break ISO 527-2 | 50 mm/min | d.a.m. | 75 MPa   |
| Tensile strain at break ISO 527-2 | 50 mm/min | d.a.m. | 3,5 %    |
| Flexural modulus ISO 178    | 2 mm/min  | d.a.m. | 6600 MPa |
| Flexural strength ISO 178    | 2 mm/min  | d.a.m. | 105 MPa  |
| Flexural strain at break ISO 178  | 2 mm/min  | d.a.m. | 3,5 %    |
| Charpy impact strength ISO 179-1/IeU | 23°C | d.a.m. | 45 kJ/m²  |
| Charpy notched impact strength ISO 179-1/IeA | 23°C | d.a.m. | 10 kJ/m²  |

---

Disclaimer  
All specifications and information given on this website are based on our current knowledge and experience. A legally binding promise of certain characteristics or suitability for a concrete individual case cannot be derived from this information. The information supplied here is not intended to release processors and users from the responsibility of carrying out their own tests and inspections in each concrete individual case. AKRO®, AKROMID®, AKROLEN®, AKROLOY®, AKROTEK®, ICX® and PRECITE® are registered trademarks of the Feddersen Group.

AKRO-PLASTIC GmbH | Im Stiefelfeld 1 | 56651 Niederzissen | Germany | akro-plastic.com


---

## Page 2

| Izod notched impact strength | 23°C | d.a.m. | 10 kJ/m² |
| ISO 180/1A | | | |
| Ball indentation hardness | 358N/30s | d.a.m. | 100 MPa |
| ISO 2039-1 | | | |

## Thermal Properties

| Temperature of deflection under load HDT/A | 1,8 MPa | 150 °C |
| ISO 75 | | |
| Temperature of deflection under load HDT/B | 0,45 MPa | 163 °C |
| ISO 75 | | |
| Melting temperature | DSC, 10K/min | 167 °C |
| ISO 11357-3 | | |
| Coefficient of linear thermal expansion | 23°C to 80°C | parallel | 0,2 10⁻⁴/K |
| ISO 11359-1/2 | 23°C to 80°C | transverse | 1,25 10⁻⁴/K |

## Flammability

| Flammability | 1,6 mm Wall thickness | HB Class |
| UL 94 | | |
| Burning rate (<100 mm/min) | > 1 mm Thickness | + |
| FMVSS 302 | | |

## General Properties

| Density | 23°C | 1,21 g/cm³ |
| ISO 1183 | | |
| Molding shrinkage | flow | 0,1 - 0,3 % |
| ISO 294-4 | transverse | 0,4 - 0,6 % |

## Electrical Properties

| Volume resistivity | d.a.m. | > 2 * 10¹¹ Ω x cm |
| IEC 62631-3-1 | | |

Disclaimer
All specifications and information given on this website are based on our current knowledge and experience. A legally binding promise of certain characteristics or suitability for a concrete individual case cannot be derived from this information. The information supplied here is not intended to release processors and users from the responsibility of carrying out their own tests and inspections in each concrete individual case. AKRO®, AKROMID®, AKROLEN®, AKROLOY®, AKROTEK®, ICX® and PRECITE® are registered trademarks of the Feddersen Group.

AKRO-PLASTIC GmbH | Im Stiefelfeld 1 | 56651 Niederzissen | Germany | akro-plastic.com


---

## Page 3

| Comparative tracking index | Test liquid A | 600 V |
|---|---|---|
| IEC 60112    |    |    |
| Dielectric strength    | 3 mm    | 18 kV/mm |
| IEC 60243    |    |    |

# Rheological Properties

| MVR    | 230°C/2,16kg | 13,5 cm³/10 min |
|---|---|---|
| ISO 1133    |    |    |

Disclaimer
All specifications and information given on this website are based on our current knowledge and experience. A legally binding promise of certain characteristics or suitability for a concrete individual case cannot be derived from this information. The information supplied here is not intended to release processors and users from the responsibility of carrying out their own tests and inspections in each concrete individual case. AKRO®, AKROMID®, AKROLEN®, AKROLOY®, AKROTEK®, ICX® and PRECITE® are registered trademarks of the Feddersen Group.

AKRO-PLASTIC GmbH | Im Stiefelfeld 1 | 56651 Niederzissen | Germany | akro-plastic.com


---

## Page 4

# Processing

The values mentioned are recommendations. We only recommend desiccant / dry air dryers or vacuum dryers. Too long a drying time and the resulting residual moisture content below the lower limit can lead to filling problems and surface defects. The specified drying time refers to closed and undamaged bagged material. When processing from previously opened bags or from octabins with polyolefin inliners, a longer drying time may be necessary. It is recommended to check the residual moisture content after the drying process.

---

1. **Drying time**  
   \[   0 - 3 \, \text{h}\]

2. **Drying temperature (t <= -30°C)**  
   \[   80 \, \degree \text{C}\]

3. **Processing moisture**  
   \[   0,1 \%\]

4. **Feed section**  
   \[   40 - 80 \, \degree \text{C}\]

5. **Temperature Zone 1 - Zone 4**  
   \[   200 - 255 \, \degree \text{C}\]

6. **Nozzle temperature**  
   \[   200 - 255 \, \degree \text{C}\]

7. **Melt temperature**  
   \[   215 - 265 \, \degree \text{C}\]

8. **Mold temperature**  
   \[   30 - 80 \, \degree \text{C}\]

9. **Holding pressure, spec.**  
   \[   300 - 800 \, \text{bar}\]

10. **Back pressure, spec.**  
    \[    50 - 100 \, \text{bar}\]

11. **Injection speed**  
    \[    \text{medium to high}\]

12. **Screw speed**  
    \[    8 - 15 \, \text{m/min}\]

---

Disclaimer  
All specifications and information given on this website are based on our current knowledge and experience. A legally binding promise of certain characteristics or suitability for a concrete individual case cannot be derived from this information. The information supplied here is not intended to release processors and users from the responsibility of carrying out their own tests and inspections in each concrete individual case. AKRO®, AKROMID®, AKROLEN®, AKROLOY®, AKROTEK®, ICX® and PRECITE® are registered trademarks of the Feddersen Group.

AKRO-PLASTIC GmbH | Im Stiefelfeld 1 | 56651 Niederzissen | Germany | akro-plastic.com

4 / 4
""" 
    result = fill_json_from_text(sample_text)
    print(json.dumps(result, indent=2, ensure_ascii=False))
