"""Guard: the hand-written JSON Schemas (config/schemas) and the Pydantic models must agree on
field names, so engineers never see one contract while the code enforces another."""
from dronecad.rules import models as M
from dronecad.rules.loader import schema_set


def item_props(schema, key):
    return set(schema["properties"][key]["items"]["properties"])


def test_field_names_match(schema_dir):
    s = schema_set(schema_dir).schemas
    pairs = [
        (item_props(s["materials"], "materials"), M.Material),
        (item_props(s["processes"], "processes"), M.ProcessRule),
        (item_props(s["structure"], "rib_rules"), M.RibRule),
        (item_props(s["structure"], "spar_rules"), M.SparRule),
        (item_props(s["structure"], "skin_rules"), M.SkinRule),
        (item_props(s["structure"], "lightening_hole_rules"), M.LighteningHoleRule),
        (item_props(s["structure"], "foam_core_rules"), M.FoamCoreRule),
        (item_props(s["structure"], "safety_factors"), M.SafetyFactor),
        (item_props(s["structure"], "deflection_rules"), M.DeflectionRule),
        (item_props(s["joints"], "fastener_library"), M.Fastener),
        (item_props(s["joints"], "edge_distance_rules"), M.EdgeDistanceRule),
        (item_props(s["joints"], "joint_types"), M.JointType),
        (item_props(s["airworthiness_checks"], "checks"), M.Check),
        (item_props(s["printers"], "printers"), M.Printer),
        (set(s["mass_budget"]["properties"]["total_budget"]["properties"]), M.TotalBudget),
        (set(s["mass_budget"]["properties"]["cg_envelope"]["properties"]), M.CgEnvelope),
        (set(s["component"]["properties"]["component"]["properties"]), M.Component),
        (set(s["balance"]["properties"]["cg_limits"]["properties"]), M.CgLimits),
        (set(s["balance"]["properties"]["mass_limits"]["properties"]), M.MassLimits),
        (set(s["balance"]["properties"]["design_cg_target"]["properties"]), M.DesignCgTargetRule),
        (set(s["ingest_classification"]["properties"]["detection"]["properties"]), M.IngDetection),
        (set(s["ingest_classification"]["properties"]["viewer_mesh"]["properties"]), M.IngViewerMesh),
        (set(s["ingest_classification"]["properties"]["orientation_repair"]["properties"]), M.Rule),
        (set(s["ingest_classification"]["properties"]["invalid_body"]["properties"]), M.Rule),
        (set(s["ingest_classification"]["properties"]["axes"]["properties"]), M.Rule),
        (set(s["ingest_classification"]["properties"]["open_surface"]["properties"]), M.IngOpenSurface),
        (set(s["ingest_classification"]["properties"]["min_size"]["properties"]), M.IngMinSize),
        (set(s["ingest_classification"]["properties"]["duplicate"]["properties"]), M.IngDuplicate),
        (set(s["ingest_classification"]["properties"]["mirror"]["properties"]), M.IngMirror),
        (set(s["ingest_classification"]["properties"]["interference"]["properties"]), M.IngInterference),
        (set(s["ingest_classification"]["properties"]["hardware"]["properties"]), M.IngHardware),
        (set(s["ingest_classification"]["properties"]["tube"]["properties"]), M.IngTube),
        (set(s["ingest_classification"]["properties"]["slab"]["properties"]), M.IngSlab),
        (set(s["ingest_classification"]["properties"]["core"]["properties"]), M.IngCore),
        (set(s["ingest_classification"]["properties"]["skin"]["properties"]), M.IngSkin),
        (set(s["ingest_classification"]["properties"]["complex"]["properties"]), M.IngComplex),
        (set(s["ingest_classification"]["properties"]["block"]["properties"]), M.IngBlock),
        (set(s["dfm_processes"]["properties"]["plant"]["properties"]), M.DfmPlant),
        (set(s["dfm_processes"]["properties"]["assembly"]["properties"]), M.DfmAssembly),
        (item_props(s["dfm_processes"], "material_prices"), M.DfmMaterialPrice),
        (item_props(s["dfm_processes"], "processes"), M.DfmProcess),
    ]
    for schema_fields, model in pairs:
        assert schema_fields == set(model.model_fields), model.__name__
    assert set(s["common"]["$defs"]["meta"]["properties"]) == set(M.Meta.model_fields)
    top = {"materials": M.MaterialsFile, "processes": M.ProcessesFile, "structure": M.StructureFile,
           "joints": M.JointsFile, "mass_budget": M.MassBudgetFile,
           "airworthiness_checks": M.ChecksFile, "component": M.ComponentFile, "printers": M.PrintersFile,
           "balance": M.BalanceFile, "ingest_classification": M.IngestClassificationFile,
           "dfm_processes": M.DfmProcessesFile}
    for name, model in top.items():
        assert set(s[name]["properties"]) == set(model.model_fields), name


def test_enums_match(schema_dir):
    import typing
    c = schema_dir and schema_set(schema_dir).schemas["common"]["$defs"]
    assert set(c["process"]["enum"]) == set(typing.get_args(M.Process))
    assert set(c["build_method"]["enum"]) == set(typing.get_args(M.BuildMethod))
    assert set(c["section"]["enum"]) == set(typing.get_args(M.Section))
