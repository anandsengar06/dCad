"""Guard: the hand-written JSON Schemas (config/schemas) and the Pydantic models must agree on
field names, so engineers never see one contract while the code enforces another."""
from dronecad.rules import models as M
from dronecad.rules import canopy_model as CNP
from dronecad.rules import changereq_model as CHG
from dronecad.rules import connectors_model as CON
from dronecad.rules import fitcheck_model as FIT
from dronecad.rules import payload_bays_model as PBY
from dronecad.rules import payload_interfaces_model as PIF
from dronecad.rules import sourcing_model as SRC
from dronecad.rules import material_import_model as MIM
from dronecad.rules import bay_generator_model as BGN
from dronecad.rules import harness_model as HAR
from dronecad.rules import keepout_model as KOZ
from dronecad.rules import remaining_model as RMN
from dronecad.rules import vacuum_casting_model as VCS
from dronecad.rules import monthly_quantity_model as QTY
from dronecad.rules import winglets_model as WGL
from dronecad.rules.loader import schema_set
from dronecad.rules import techniques_model as TEC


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
        (item_props(s["joints"], "dowel_pin_stock"), M.DowelPinStock),
        (set(s["joints"]["properties"]["joint_classification"]["properties"]), M.JointClassification),
        (item_props(s["joints"]["properties"]["joint_classification"], "locations"), M.JointClassEntry),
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
        (set(s["ingest_classification"]["properties"]["control_surface_body"]["properties"]), M.IngControlSurfaceBody),
        (set(s["ingest_classification"]["properties"]["small_plate"]["properties"]), M.IngSmallPlate),
        (set(s["ingest_classification"]["properties"]["tube"]["properties"]), M.IngTube),
        (set(s["ingest_classification"]["properties"]["slab"]["properties"]), M.IngSlab),
        (set(s["ingest_classification"]["properties"]["core"]["properties"]), M.IngCore),
        (set(s["ingest_classification"]["properties"]["skin"]["properties"]), M.IngSkin),
        (set(s["ingest_classification"]["properties"]["complex"]["properties"]), M.IngComplex),
        (set(s["ingest_classification"]["properties"]["block"]["properties"]), M.IngBlock),
        (set(s["techniques"]["properties"]["make_defaults"]["properties"]), TEC.TecMakeDefaults),
        (set(s["epp"]["properties"]["locating_keys"]["properties"]), TEC.EppLocatingKeys),
        (set(s["epp"]["properties"]["cover_family"]["properties"]), TEC.EppCoverFamily),
        (set(s["epp"]["properties"]["root_joint"]["properties"]), TEC.EppRootJoint),
        (set(s["dfm_processes"]["properties"]["plant"]["properties"]), M.DfmPlant),
        (set(s["dfm_processes"]["properties"]["assembly"]["properties"]), M.DfmAssembly),
        (item_props(s["dfm_processes"], "material_prices"), M.DfmMaterialPrice),
        (item_props(s["dfm_processes"], "processes"), M.DfmProcess),
        # component extension (change-request roadmap)
        (set(s["component"]["properties"]["component"]["properties"]["battery"]["properties"]), M.BatteryInfo),
        (set(s["component"]["properties"]["component"]["properties"]["payload"]["properties"]), M.PayloadInfo),
        (set(s["component"]["properties"]["component"]["properties"]["payload"]["properties"]["cg_offset_range_mm"]["properties"]), M.CgOffsetRange),
        (item_props(s["component"]["properties"]["component"], "connectors"), M.ComponentConnectorRef),
        # connectors.yaml
        (item_props(s["connectors"], "connectors"), CON.Connector),
        # payload_bays.yaml
        (set(s["payload_bays"]["properties"]["ui_defaults"]["properties"]), PBY.UiDefaultsNote),
        (set(s["payload_bays"]["properties"]["clearance"]["properties"]), PBY.PbyClearance),
        (set(s["payload_bays"]["properties"]["swell"]["properties"]), PBY.PbySwell),
        (set(s["payload_bays"]["properties"]["retention"]["properties"]), PBY.PbyRetention),
        (set(s["payload_bays"]["properties"]["vent"]["properties"]), PBY.PbyVent),
        (set(s["payload_bays"]["properties"]["connector_zone"]["properties"]), PBY.PbyConnectorZone),
        (set(s["payload_bays"]["properties"]["cable"]["properties"]), PBY.PbyCable),
        (item_props(s["payload_bays"]["properties"]["cable"], "wire_classes"), PBY.WireClass),
        (set(s["payload_bays"]["properties"]["tray"]["properties"]), PBY.PbyTray),
        (set(s["payload_bays"]["properties"]["hatch"]["properties"]), PBY.PbyHatch),
        (set(s["payload_bays"]["properties"]["antenna"]["properties"]), PBY.PbyAntenna),
        (item_props(s["payload_bays"]["properties"]["antenna"], "zones"), PBY.AntennaZone),
        (item_props(s["payload_bays"], "flags"), PBY.PbyFlag),
        # payload_interfaces.yaml
        (set(s["payload_interfaces"]["properties"]["definition"]["properties"]), PIF.PifDefinition),
        (item_props(s["payload_interfaces"]["properties"]["definition"], "mounting_pattern_kinds"), PIF.PatternKind),
        (item_props(s["payload_interfaces"], "interfaces"), PIF.PifInterface),
        (set(s["payload_interfaces"]["properties"]["interfaces"]["items"]["properties"]["mounting_pattern"]["properties"]), PIF.InterfacePattern),
        (item_props(s["payload_interfaces"]["properties"]["interfaces"]["items"], "connector_slots"), PIF.ConnectorSlot),
        (set(s["payload_interfaces"]["properties"]["swap"]["properties"]), PIF.PifSwap),
        (set(s["payload_interfaces"]["properties"]["ballast"]["properties"]), PIF.PifBallast),
        (set(s["payload_interfaces"]["properties"]["compatibility"]["properties"]), PIF.PifCompat),
        # changereq.yaml
        (set(s["changereq"]["properties"]["record"]["properties"]), CHG.ChgRecord),
        (set(s["changereq"]["properties"]["tolerances"]["properties"]), CHG.ChgTolerances),
        (set(s["changereq"]["properties"]["documents"]["properties"]), CHG.ChgDocuments),
        (item_props(s["changereq"]["properties"]["documents"], "documents"), CHG.DocDependency),
        (set(s["changereq"]["properties"]["release"]["properties"]), CHG.ChgRelease),
        (set(s["changereq"]["properties"]["carry_over"]["properties"]), CHG.ChgCarryOver),
        (set(s["changereq"]["properties"]["tooling"]["properties"]), CHG.ChgTooling),
        (set(s["changereq"]["properties"]["revision_match"]["properties"]), CHG.ChgRevisionMatch),
        (item_props(s["changereq"]["properties"]["tooling"], "tool_rework_cost_eur_by_family"), CHG.ToolRework),
        # canopy.yaml
        (set(s["canopy"]["properties"]["options"]["properties"]), CNP.CanopyOptions),
        (set(s["canopy"]["$defs"]["option_entry"]["properties"]), CNP.OptionEntry),
        (set(s["canopy"]["properties"]["opening"]["properties"]), CNP.CnpOpening),
        (set(s["canopy"]["properties"]["rim"]["properties"]), CNP.CnpRim),
        (set(s["canopy"]["properties"]["canopy"]["properties"]), CNP.CnpCanopy),
        (item_props(s["canopy"], "latch_types"), CNP.CnpLatch),
        (set(s["canopy"]["properties"]["hinge"]["properties"]), CNP.CnpHinge),
        (item_props(s["canopy"]["properties"]["hinge"], "sides"), CNP.HingeSideOption),
        (set(s["canopy"]["properties"]["seal"]["properties"]), CNP.CnpSeal),
        (set(s["canopy"]["properties"]["integration"]["properties"]), CNP.CnpIntegration),
        (item_props(s["canopy"], "flags"), CNP.CnpFlag),
        # fitcheck.yaml
        (set(s["fitcheck"]["properties"]["print_profile"]["properties"]), FIT.FitPrint),
        (set(s["fitcheck"]["properties"]["gauges"]["properties"]), FIT.FitGauges),
        (set(s["fitcheck"]["properties"]["time_estimate"]["properties"]), FIT.FitTime),
        (item_props(s["fitcheck"]["properties"]["time_estimate"], "overrides"), FIT.TimeOverride),
        (set(s["fitcheck"]["properties"]["record"]["properties"]), FIT.FitRecord),
        (set(s["fitcheck"]["properties"]["link"]["properties"]), FIT.FitLink),
        # sourcing.yaml
        (set(s["sourcing"]["properties"]["directory"]["properties"]), SRC.SrcDirectory),
        (set(s["sourcing"]["properties"]["no_supplier"]["properties"]), SRC.SrcFlag),
        (set(s["sourcing"]["properties"]["lead_time"]["properties"]), SRC.SrcLeadTime),
        (set(s["sourcing"]["properties"]["moq"]["properties"]), SRC.SrcMoq),
        (set(s["sourcing"]["properties"]["pricing"]["properties"]), SRC.SrcPricing),
        # bay_generator.yaml (printable bay / canopy / fit-check generator)
        (set(s["bay_generator"]["properties"]["shell"]["properties"]), BGN.BgnShell),
        (set(s["bay_generator"]["properties"]["tray"]["properties"]), BGN.BgnTray),
        (set(s["bay_generator"]["properties"]["latch"]["properties"]), BGN.BgnLatch),
        (set(s["bay_generator"]["properties"]["window"]["properties"]), BGN.BgnWindow),
        (set(s["bay_generator"]["properties"]["cable"]["properties"]), BGN.BgnCable),
        (set(s["bay_generator"]["properties"]["mount"]["properties"]), BGN.BgnMount),
        (set(s["bay_generator"]["properties"]["retention"]["properties"]), BGN.BgnRetention),
        (set(s["bay_generator"]["properties"]["canopy"]["properties"]), BGN.BgnCanopy),
        (set(s["bay_generator"]["properties"]["fitcheck"]["properties"]), BGN.BgnFit),
        (set(s["bay_generator"]["properties"]["numbering"]["properties"]), BGN.BgnNumbering),
        (item_props(s["bay_generator"], "flags"), BGN.BgnFlag),
        # harness.yaml (wiring harness planning)
        (set(s["harness"]["properties"]["wire"]["properties"]), HAR.HarWire),
        (item_props(s["harness"]["properties"]["wire"], "classes"), HAR.WireClass),
        (set(s["harness"]["properties"]["selection"]["properties"]), HAR.HarSelection),
        (set(s["harness"]["properties"]["voltage_drop"]["properties"]), HAR.HarVoltageDrop),
        (set(s["harness"]["properties"]["routing"]["properties"]), HAR.HarRouting),
        (set(s["harness"]["properties"]["connector_rating"]["properties"]), HAR.HarConnectorRating),
        (set(s["harness"]["properties"]["pinout"]["properties"]), HAR.HarPinout),
        (set(s["harness"]["properties"]["bom"]["properties"]), HAR.HarBom),
        (item_props(s["harness"], "flags"), HAR.HarFlag),
        # keepout.yaml (antenna / GPS keep-out zones)
        (set(s["keepout"]["properties"]["antennas"]["properties"]), KOZ.KozAntennas),
        (item_props(s["keepout"]["properties"]["antennas"], "kinds"), KOZ.AntennaKind),
        (set(s["keepout"]["properties"]["distances"]["properties"]), KOZ.KozDistances),
        (item_props(s["keepout"]["properties"]["distances"], "per_antenna_kind"), KOZ.DistanceRow),
        (set(s["keepout"]["properties"]["sources"]["properties"]), KOZ.KozSources),
        (item_props(s["keepout"]["properties"]["sources"], "component_type_map"), KOZ.ComponentTypeMap),
        (item_props(s["keepout"]["properties"]["sources"], "proposal_keywords"), KOZ.ProposalKeywords),
        (set(s["keepout"]["properties"]["check"]["properties"]), KOZ.KozCheck),
        (set(s["keepout"]["properties"]["separation"]["properties"]), KOZ.KozSeparation),
        (item_props(s["keepout"], "flags"), KOZ.KozFlag),
        # material_import.yaml (material library import / release / assignment)
        (set(s["material_import"]["properties"]["import_limits"]["properties"]), MIM.ImportLimits),
        (set(s["material_import"]["properties"]["release_policy"]["properties"]), MIM.ReleasePolicy),
        (set(s["material_import"]["properties"]["unreleased_use"]["properties"]), MIM.UnreleasedUse),
        (set(s["material_import"]["properties"]["no_process_mapping"]["properties"]), MIM.NoProcessMapping),
        (set(s["material_import"]["properties"]["placeholder_material"]["properties"]), MIM.PlaceholderMaterial),
        (set(s["material_import"]["properties"]["auto_assign"]["properties"]), MIM.AutoAssign),
        (set(s["material_import"]["properties"]["auto_unmatched"]["properties"]), MIM.AutoUnmatched),
        (set(s["material_import"]["properties"]["auto_assign"]["properties"]["mappings"]["items"]["properties"]), MIM.AutoMapping),
        # remaining.yaml (linkage, living hinge, fuselage quick-release, mesh guard, snapshot parity)
        (set(s["remaining"]["properties"]["linkage"]["properties"]), RMN.RmnLinkage),
        (set(s["remaining"]["properties"]["servo_arm_slot"]["properties"]), RMN.RmnServoArmSlot),
        (set(s["remaining"]["properties"]["pushrod_guide_tube"]["properties"]), RMN.RmnGuideTube),
        (set(s["remaining"]["properties"]["printed_pushrod"]["properties"]), RMN.RmnPrintedPushrod),
        (set(s["remaining"]["properties"]["living_hinge"]["properties"]), RMN.RmnLivingHinge),
        (set(s["remaining"]["properties"]["living_hinge"]["properties"]["materials"]["items"]["properties"]), RMN.HingeMaterial),
        (set(s["remaining"]["properties"]["fuselage_quick_release"]["properties"]), RMN.RmnFuselageQr),
        (set(s["remaining"]["properties"]["mesh_guard"]["properties"]), RMN.RmnMeshGuard),
        (set(s["remaining"]["properties"]["snapshot"]["properties"]), RMN.RmnSnapshot),
        # vacuum_casting.yaml
        (set(s["vacuum_casting"]["properties"]["workshop"]["properties"]), VCS.VcsWorkshop),
        (set(s["vacuum_casting"]["properties"]["split"]["properties"]), VCS.VcsSplit),
        (item_props(s["vacuum_casting"], "silicones"), VCS.VcsSilicone),
        (item_props(s["vacuum_casting"], "resins"), VCS.VcsResin),
        (set(s["vacuum_casting"]["properties"]["mould"]["properties"]), VCS.VcsMould),
        (set(s["vacuum_casting"]["properties"]["gating"]["properties"]), VCS.VcsGating),
        (set(s["vacuum_casting"]["properties"]["undercut"]["properties"]), VCS.VcsUndercut),
        (item_props(s["vacuum_casting"]["properties"]["undercut"], "max_undercut_depth"), VCS.UndercutDepth),
        (set(s["vacuum_casting"]["properties"]["part"]["properties"]), VCS.VcsPart),
        # monthly_quantity.yaml
        (set(s["monthly_quantity"]["properties"]["input"]["properties"]), QTY.QtyInput),
        (item_props(s["monthly_quantity"], "bands"), QTY.QtyBand),
        (set(s["monthly_quantity"]["properties"]["bands"]["items"]["properties"]["processes"]["properties"]), QTY.QtyProcesses),
        (set(s["monthly_quantity"]["properties"]["composite"]["properties"]), QTY.QtyComposite),
        # winglets.yaml (both type lists use $defs.type)
        (set(s["winglets"]["properties"]["selection"]["properties"]), WGL.WglSelection),
        (set(s["winglets"]["properties"]["geometry"]["properties"]), WGL.WglGeometry),
        (set(s["winglets"]["properties"]["ranges"]["properties"]), WGL.WglRanges),
        (set(s["winglets"]["$defs"]["type"]["properties"]), WGL.WingletType),
        (set(s["winglets"]["properties"]["manufacturing"]["properties"]), WGL.WglManufacturing),
        (set(s["winglets"]["properties"]["step_upload"]["properties"]), WGL.WglStepUpload),
    ]
    for schema_fields, model in pairs:
        assert schema_fields == set(model.model_fields), model.__name__
    assert set(s["common"]["$defs"]["meta"]["properties"]) == set(M.Meta.model_fields)
    top = {"materials": M.MaterialsFile, "processes": M.ProcessesFile, "structure": M.StructureFile,
           "joints": M.JointsFile, "mass_budget": M.MassBudgetFile,
           "airworthiness_checks": M.ChecksFile, "component": M.ComponentFile, "printers": M.PrintersFile,
           "balance": M.BalanceFile, "ingest_classification": M.IngestClassificationFile,
           "dfm_processes": M.DfmProcessesFile, "connectors": CON.ConnectorsFile, "payload_bays": PBY.PayloadBaysFile,
           "payload_interfaces": PIF.PayloadInterfacesFile, "changereq": CHG.ChangeReqFile, "canopy": CNP.CanopyFile,
           "fitcheck": FIT.FitCheckFile, "sourcing": SRC.SourcingFile, "material_import": MIM.MaterialImportFile,
           "bay_generator": BGN.BayGeneratorFile, "harness": HAR.HarnessFile, "keepout": KOZ.KeepoutFile, "remaining": RMN.RemainingFile,
           "vacuum_casting": VCS.VacuumCastingFile, "monthly_quantity": QTY.MonthlyQuantityFile, "winglets": WGL.WingletsFile, "epp": TEC.EppFile}
    for name, model in top.items():
        assert set(s[name]["properties"]) == set(model.model_fields), name


def test_enums_match(schema_dir):
    import typing
    c = schema_dir and schema_set(schema_dir).schemas["common"]["$defs"]
    assert set(c["process"]["enum"]) == set(typing.get_args(M.Process))
    assert set(c["build_method"]["enum"]) == set(typing.get_args(M.BuildMethod))
    assert set(c["section"]["enum"]) == set(typing.get_args(M.Section))
    comp = schema_set(schema_dir).schemas["component"]["properties"]["component"]["properties"]["component_type"]["enum"]
    assert set(comp) == set(typing.get_args(M.ComponentType))
    # enums shared between the canopy / connector / bay / fit-check schemas and their models
    S = schema_set(schema_dir).schemas
    assert set(S["connectors"]["properties"]["connectors"]["items"]["properties"]["use"]["enum"]) == set(CON.CONNECTOR_USES)
    assert set(S["canopy"]["properties"]["latch_types"]["items"]["properties"]["latch_type"]["enum"]) == set(CNP.LATCH_TYPES)
    assert set(S["canopy"]["properties"]["flags"]["items"]["properties"]["topic"]["enum"]) == set(CNP.FLAG_TOPICS)
    assert set(S["canopy"]["properties"]["hinge"]["properties"]["sides"]["items"]["properties"]["id"]["enum"]) == set(CNP.HINGE_SIDES)
    assert set(S["payload_bays"]["properties"]["flags"]["items"]["properties"]["topic"]["enum"]) == set(PBY.FLAG_TOPICS)
    assert set(S["changereq"]["properties"]["documents"]["properties"]["documents"]["items"]["properties"]["id"]["enum"]) == set(CHG.DOCUMENT_IDS)
    assert set(S["fitcheck"]["$defs"]["fit_item"]["enum"]) == set(FIT.FIT_ITEMS)
    assert set(S["sourcing"]["properties"]["directory"]["properties"]["default_status"]["enum"]) == set(SRC.STATUSES)
    assert set(S["bay_generator"]["properties"]["flags"]["items"]["properties"]["topic"]["enum"]) == set(BGN.FLAG_TOPICS)
    # harness / keep-out enums (link kinds, flag topics, source kinds, status)
    assert set(S["harness"]["properties"]["voltage_drop"]["properties"]["applies_to_kinds"]["items"]["enum"]) == set(HAR.LINK_KINDS)
    assert set(S["harness"]["properties"]["flags"]["items"]["properties"]["topic"]["enum"]) == set(HAR.FLAG_TOPICS)
    assert set(S["keepout"]["properties"]["flags"]["items"]["properties"]["topic"]["enum"]) == set(KOZ.FLAG_TOPICS)
    assert set(S["keepout"]["$defs"]["source_kind"]["enum"]) == set(KOZ.SOURCE_KINDS)
    assert set(S["keepout"]["properties"]["sources"]["properties"]["component_type_map"]["items"]["properties"]["component_type"]["enum"]) == set(typing.get_args(M.ComponentType))
    # material auto-assign mapping: roles / process families / library families are the same sets the code uses
    from dronecad.geometry.assembly import PROCESS_FAMILIES, ROLES
    from dronecad.materials.library import FAMILIES
    mp = S["material_import"]["properties"]["auto_assign"]["properties"]["mappings"]["items"]["properties"]
    assert set(mp["role"]["enum"]) == set(typing.get_args(MIM.BodyRole)) == set(ROLES)
    assert set(mp["process_family"]["enum"]) == set(typing.get_args(MIM.BodyProcessFamily)) == set(PROCESS_FAMILIES)
    assert set(mp["accepts_families"]["items"]["enum"]) == set(typing.get_args(MIM.LibFamily)) == set(FAMILIES)
    assert set(S["material_import"]["properties"]["auto_unmatched"]["properties"]["ambiguous_policy"]["enum"]) == set(typing.get_args(MIM.AutoUnmatched.model_fields["ambiguous_policy"].annotation))


def test_material_import_columns_match_the_materials_rule_model():
    """The import validator accepts the same constraints as rules/models.py Material for every field they share, and every
    numeric import column has a legal unit suffix (rules/units.py)."""
    from dronecad.materials.library import FIELDS, NUMERIC, ImportedMaterial
    from dronecad.rules.units import has_valid_unit_name
    shared = set(M.Material.model_fields) & set(ImportedMaterial.model_fields)
    assert {"id", "family", "density_kg_m3", "thickness_min_mm", "thickness_max_mm", "allowable_tensile_mpa", "allowable_compressive_mpa",
            "allowable_shear_mpa", "mass_allowance_pct", "requires_hardened_nozzle", "processes"} <= shared
    ja, jb = M.Material.model_json_schema()["properties"], ImportedMaterial.model_json_schema()["properties"]

    def bounds(p):
        p = next((x for x in p.get("anyOf", [p]) if x.get("type") != "null"), p)
        return {k: p.get(k) for k in ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum", "type")}
    for f in shared - {"processes"}:
        assert bounds(ja[f]) == bounds(jb[f]), f
    for f in NUMERIC:
        assert has_valid_unit_name(f), f
    assert set(NUMERIC) <= set(FIELDS)


def test_mounts_and_recovery_schemas_match_models(schema_dir):
    """mounts.yaml / recovery.yaml (w3/mounts): every schema object has exactly the fields of its Pydantic model, and the enums agree."""
    import typing
    from dronecad.rules import mounts_model as MNT
    from dronecad.rules import recovery_model as RCV
    S = schema_set(schema_dir).schemas
    m, r = S["mounts"]["properties"], S["recovery"]["properties"]
    pairs = [(set(S["mounts"]["properties"]), MNT.MountsFile), (set(S["recovery"]["properties"]), RCV.RecoveryFile),
             (set(m["defaults"]["properties"]), MNT.MntDefaults), (set(m["fasteners"]["items"]["properties"]), MNT.MntFastener),
             (set(m["motor_mount"]["properties"]), MNT.MntMotor), (set(m["tube_clamp"]["properties"]), MNT.MntTubeClamp),
             (set(m["flange"]["properties"]), MNT.MntFlange), (set(m["gear_mount"]["properties"]), MNT.MntGear),
             (set(m["prop_clearance"]["properties"]), MNT.MntClearance), (set(m["keep_out"]["properties"]), MNT.MntKeepOut),
             (set(m["flags"]["items"]["properties"]), MNT.MntFlag),
             (set(r["defaults"]["properties"]), RCV.RcvDefaults), (set(r["bay"]["properties"]), RCV.RcvBay), (set(r["hatch"]["properties"]), RCV.RcvHatch),
             (set(r["deployment"]["properties"]), RCV.RcvDeployment), (set(r["integration"]["properties"]), RCV.RcvIntegration),
             (set(r["flags"]["items"]["properties"]), RCV.RcvFlag)]
    for fields, model in pairs:
        assert fields == set(model.model_fields), model.__name__
    assert set(m["flags"]["items"]["properties"]["topic"]["enum"]) == set(MNT.FLAG_TOPICS)
    assert set(r["flags"]["items"]["properties"]["topic"]["enum"]) == set(RCV.FLAG_TOPICS)
    assert set(r["defaults"]["properties"]["directions_allowed"]["items"]["enum"]) == set(RCV.DIRECTIONS)
    assert set(r["hatch"]["properties"]["default_latch_type"]["enum"]) == set(CNP.LATCH_TYPES)
