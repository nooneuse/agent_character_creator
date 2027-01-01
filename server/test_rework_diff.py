# SPDX-License-Identifier: Apache-2.0
"""Small glTF pairs. Every edit below is independent of the source projects."""
import json
import struct
import unittest

from server.services.rework_diff import compare_vrm, group, review
from server.services.skirt_weights import _glb
from server.test_skirt_weights import fixture


def model(edit=lambda doc, blob: None):
    doc, data = _glb(fixture())
    blob = bytearray(data)
    doc["nodes"][-1]["name"] = "root"
    doc["nodes"][0]["name"] = "leftHand"
    doc["skins"][1]["joints"] = [0, 1, 2, 3, 4]
    doc["nodes"][6].pop("mesh")
    doc["nodes"][6].pop("skin")
    doc["extensions"]["VRMC_springBone"].update(
        colliders=[dict(node=0, shape=dict(sphere=dict(radius=0.05)))],
        colliderGroups=[dict(name="Leg", colliders=[0])],
        springs=[dict(name="Skirt_B", center=2, joints=[dict(node=3, stiffness=1)], colliderGroups=[0])])
    prim = doc["meshes"][0]["primitives"][0]
    doc["meshes"][0]["extras"] = dict(targetNames=["blink"])
    doc["accessors"].append(dict(bufferView=len(doc["bufferViews"]), count=4, type="VEC3", componentType=5126))
    doc["bufferViews"].append(dict(buffer=0, byteOffset=len(blob), byteLength=48))
    blob.extend(struct.pack("<12f", 1, *([0] * 11)))
    prim["targets"] = [{"POSITION": len(doc["accessors"])-1}]
    doc["extensions"]["VRMC_vrm"].update(
        specVersion="1.0", lookAt=dict(type="expression", rangeMapVerticalUp=dict(outputScale=1)),
        expressions=dict(preset=dict(blink=dict(morphTargetBinds=[dict(node=5, index=0, weight=1)]))))
    doc["materials"] = [dict(name="silk", extensions={"VRMC_materials_mtoon": dict(shadeMultiplyTexture=dict(index=0))})]
    prim["material"] = 0
    doc["textures"] = [dict(source=0)]
    doc["images"] = [dict(bufferView=len(doc["bufferViews"]))]
    doc["bufferViews"].append(dict(buffer=0, byteOffset=len(blob), byteLength=4))
    blob.extend(b"rgba")
    doc["buffers"][0]["byteLength"] = len(blob)
    edit(doc, blob)
    encoded = json.dumps(doc).encode()
    encoded += b" " * (-len(encoded) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, len(encoded)+len(blob)+28, len(encoded), b"JSON") +
            encoded + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


def diff(edit, expected=None):
    return {g["key"]: g for g in compare_vrm(model(), model(edit), expected or {})}


class ModelDiffTests(unittest.TestCase):
    def test_cross_file_review_keeps_categories_and_unverified_sources_separate(self):
        expected = {"material": ["left"]}
        skin = group("skin", {}, {"left": 1, "right": 1}, expected)
        other = group("skin", {"left": 1, "right": 1}, {}, expected)
        mat = group("material", {}, {"left": 1}, expected)
        def summary(groups):
            return review(dict(sources=[dict(path="a.vrm", groups=[skin, mat]), dict(path="a.blend", groups=groups)]))
        result = summary([other, group("material", {}, {}, expected)])
        self.assertEqual(result["counts"], {"expected": 1, "unexpected": 2})
        a, b, c = result["items"]
        self.assertEqual([s["state"] for s in a["sources"]], ["added", "removed"])
        self.assertEqual(b["sources"][1]["index"], 1)
        self.assertEqual(c["sources"][1]["state"], "unsupported")
        self.assertEqual(summary([group("skin", {}, {}, expected)])["items"][0]["sources"][1]["state"], "unreported")
        self.assertEqual(summary([])["items"][0]["sources"][1]["state"], "unchecked")
        self.assertEqual(summary([other])["items"][2]["sources"][1]["state"], "unsupported")
        broken = group("skin", {}, {}, expected, ["error"])
        self.assertEqual(summary([broken])["items"][0]["sources"][1]["state"], "unknown")

    def test_expected_changes_can_still_disagree_across_files(self):
        expected = {"skin": ["*"]}
        def source(path, before, after, issues=()):
            return dict(path=path, groups=[group("skin", before, after, expected, issues)])
        vrm = source("a.vrm", {"leg": 1}, {"leg": 2, "coat": 1})
        blend = source("a.blend", {"leg": 1, "coat": 1}, {"leg": 1})
        result = review(dict(sources=[vrm, blend]))
        self.assertEqual(result["counts"], {"expected": 2})
        self.assertEqual(result["discrepancies"], 2)
        self.assertEqual([[s["state"] for s in i["sources"]] for i in result["items"]],
                         [["added", "removed"], ["changed", "unreported"]])
        for other in [dict(path="a.blend", groups=[]), source("a.blend", {}, {}, ["error"]), vrm]:
            self.assertEqual(review(dict(sources=[vrm, other]))["discrepancies"], 0)
        vrm["groups"][0]["binding_only"] = [dict(meshes=["skirt"])]
        other = source("a.blend", {"leg": 1}, {"leg": 2, "coat": 1, "skirt": 1})
        result = review(dict(sources=[vrm, other]))
        self.assertEqual([i["name"] for i in result["items"] if i["discrepancy"]], ["skirt"])

    def test_format_specific_records_do_not_mask_comparable_shape_keys(self):
        def source(path, bones, expressions):
            return dict(path=path, groups=[group(key, {}, dict.fromkeys(names, 1), {})
                         for key, names in (("skeleton", bones), ("expression", expressions))])
        vrm = source("a.vrm", ["node/hips", "bind/hips", "humanoid"],
                     ["preset/happy", "custom/smile", "Face/happy"])
        blend = source("a.blend", ["Armature/hips"], ["Face/happy", "Face/blink"])
        for sources in ([vrm, blend], [blend, vrm]):
            result = review(dict(sources=sources))
            self.assertEqual([i["name"] for i in result["items"] if i["discrepancy"]], ["Face/blink"])
            for item in result["items"]:
                if not item["name"].startswith("Face/"):
                    self.assertIn("format_specific", [s["state"] for s in item["sources"]])
        other = source("b.blend", [], [])
        self.assertEqual(review(dict(sources=[blend, other]))["discrepancies"], 3)

    def test_indices_are_not_identity(self):
        def reorder(d, blob):
            d["nodes"][0], d["nodes"][4] = d["nodes"][4], d["nodes"][0]
            for s in d["skins"]:
                s["joints"] = [{0: 4, 4: 0}.get(i, i) for i in s["joints"]]
            for b in d["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"].values():
                b["node"] = {0: 4, 4: 0}.get(b["node"], b["node"])
            d["extensions"]["VRMC_springBone"]["colliders"][0]["node"] = 4
            d["bufferViews"].reverse()
            for item in d["images"] + d["accessors"]:
                item["bufferView"] = len(d["bufferViews"]) - 1 - item["bufferView"]
            d["accessors"][0], d["accessors"][1] = d["accessors"][1], d["accessors"][0]
            d["meshes"][0]["primitives"][0]["attributes"].update(POSITION=1, JOINTS_0=0)
        report = diff(reorder)
        self.assertEqual(report["skin"]["status"], "same")
        self.assertFalse(any(g["changes"] for g in report.values()))
        self.assertEqual(report["expression"]["status"], "unknown")
        self.assertIn("12 项缺少", report["expression"]["issues"][0])

    def test_expected_spring_and_surprise_hand_weight(self):
        def edit(d, blob):
            d["extensions"]["VRMC_springBone"]["springs"][0]["joints"][0]["stiffness"] = 2
            blob[d["bufferViews"][1]["byteOffset"]] = 2
        report = diff(edit, {"physics": ["Skirt_B"]})
        spring = report["physics"]["changes"][0]
        self.assertEqual(spring["scope"], "expected")
        self.assertEqual(spring["fields"], ["joints.0.stiffness"])
        skin = report["skin"]["changes"][0]
        self.assertEqual(skin["scope"], "unexpected")
        self.assertEqual(skin["changed_rows"], 1)
        self.assertEqual(skin["bones"]["leftHand"], 1)

    def test_topology_remap_does_not_claim_vertex_correspondence(self):
        def edit(d, blob):
            blob[d["bufferViews"][1]["byteOffset"]] = 2
            struct.pack_into("<3H", blob, d["bufferViews"][5]["byteOffset"], 3, 2, 0)
        result = diff(edit)
        self.assertIn("拓扑", result["skin"]["changes"][0]["note"])
        self.assertNotIn("changed_rows", result["skin"]["changes"][0])

    def test_morph_delta_and_image_bytes_not_names(self):
        def edit(d, blob):
            struct.pack_into("<f", blob, len(blob)-52, 0)
            blob[-1] = 0
            d["extensions"]["VRMC_vrm"]["lookAt"]["rangeMapVerticalUp"]["outputScale"] = 0
        result = diff(edit)
        blink = next(c for c in result["expression"]["changes"] if c["name"] == "preset/blink")
        self.assertTrue(blink["before"]["bound"])
        self.assertFalse(blink["after"]["bound"])
        self.assertEqual(result["material"]["changes"][0]["name"], "silk")
        self.assertEqual(result["gaze"]["status"], "changed")

    def test_collider_references_parent_and_rest(self):
        def edit(d, blob):
            d["nodes"][4]["children"] = [3]
            d["nodes"][2]["translation"] = [0, 1, 0]
            d["extensions"]["VRMC_springBone"]["colliders"][0]["shape"]["sphere"]["radius"] = 0.1
        result = diff(edit)
        self.assertEqual(len(result["skeleton"]["changes"]), 2)
        self.assertIn("Skirt_B", [c["name"] for c in result["physics"]["changes"]])

    def test_scene_visibility_and_default_morph_weight(self):
        hidden = diff(lambda d, b: d.update(scene=0, scenes=[dict(nodes=[2])]))
        self.assertIn("transform.active", hidden["mesh"]["changes"][0]["fields"])
        initial = diff(lambda d, b: d["meshes"][0].update(weights=[0.5]))
        self.assertEqual(initial["mesh"]["status"], "same")
        self.assertEqual(initial["expression"]["status"], "changed")

    def test_unsupported_and_ambiguous_are_unknown(self):
        result = diff(lambda d, b: d["nodes"][1].update(name="leftHand"))
        self.assertEqual({g["status"] for g in result.values()}, {"unknown"})
        result = diff(lambda d, b: d["accessors"][0].update(sparse={}))
        self.assertTrue(result["mesh"]["issues"])
        self.assertEqual(result["mesh"]["status"], "unknown")
        self.assertEqual(result["mesh"]["changes"], [])
        self.assertTrue(result["skin"]["issues"])
        self.assertEqual(result["physics"]["status"], "same")


def constrained(kind="rotation", owner=3, **settings):
    def edit(d, blob):
        d["nodes"][owner]["extensions"] = {
            "VRMC_node_constraint": dict(specVersion="1.0", constraint={kind: settings})}
    return model(edit)


def group_of(key, a, b, expected=None):
    return next(g for g in compare_vrm(a, b, expected or {}) if g["key"] == key)


class ConstraintTests(unittest.TestCase):
    def test_only_weight_changes_including_zero(self):
        a = constrained(source=0, weight=.5)
        b = constrained(source=0, weight=0)
        groups = compare_vrm(a, b, {"constraint": ["bone_3"]})
        self.assertEqual([g["key"] for g in groups if g["changes"]], ["constraint"])
        change, = next(g for g in groups if g["key"] == "constraint")["changes"]
        self.assertEqual(change["scope"], "expected")
        self.assertEqual(change["fields"], ["weight"])
        self.assertEqual(change["after"], dict(type="rotation", source="leftHand", weight=0))

    def test_mesh_destination_default_and_reindex(self):
        a = constrained("aim", owner=5, source=0, aimAxis="NegativeY")
        def edit(d, blob):
            d["nodes"][4]["name"] = "leftHand"
            d["nodes"][0]["name"] = "other"
            rule = dict(source=4, aimAxis="NegativeY", weight=1)
            d["nodes"][5]["extensions"] = {
                "VRMC_node_constraint": dict(specVersion="1.0", constraint=dict(aim=rule))}
        self.assertEqual(group_of("constraint", a, model(edit))["status"], "same")
        added, = group_of("constraint", model(), a, {"skin": ["cloth"]})["changes"]
        self.assertEqual((added["name"], added["state"], added["scope"]), ("cloth", "added", "unexpected"))
        self.assertEqual(group_of("constraint", a, model())["changes"][0]["state"], "removed")

    def test_source_kind_and_axis(self):
        a = constrained("roll", source=0, rollAxis="X")
        b = constrained("roll", source=1, rollAxis="Z")
        c = constrained("aim", source=1, aimAxis="PositiveX")
        self.assertEqual(group_of("constraint", a, b)["changes"][0]["fields"], ["axis", "source"])
        self.assertEqual(group_of("constraint", b, c)["changes"][0]["fields"], ["axis", "type"])

    def test_malformed_constraint_does_not_imply_deletion(self):
        a = constrained(source=0)
        for broken in (constrained(source=88), constrained(source=3), constrained(source=0, weight=True),
                       constrained(source=0, weight=1.1), constrained("roll", source=0, rollAxis="PositiveX"),
                       constrained("aim", source=1), constrained("other", source=0)):
            report = {g["key"]: g for g in compare_vrm(a, broken, {})}
            self.assertEqual(report["constraint"]["status"], "unknown")
            self.assertTrue(report["constraint"]["issues"])
            self.assertFalse(report["constraint"]["changes"])
            self.assertEqual(report["skeleton"]["status"], "same")


class BindingTests(unittest.TestCase):
    def test_only_unused_joint_changes_grouped_by_scope(self):
        def copies(d, blob, extra=False):
            for name in ("button", "collar"):
                d["nodes"].append(dict(name=name, skin=0, mesh=0))
            if extra:
                d["skins"][0]["joints"].append(7)
        g = group_of("skin", model(copies), model(lambda d, b: copies(d, b, True)), {"skin": ["button"]})
        self.assertEqual(g["status"], "changed")
        self.assertEqual(g["changes"], [])
        self.assertEqual({t["scope"]: t["meshes"] for t in g["binding_only"]},
                         {"expected": ["button"], "unexpected": ["cloth", "collar"]})

    def test_weight_or_topology_change_not_collapsed(self):
        def edit(d, blob):
            d["skins"][0]["joints"].append(7)
            blob[d["bufferViews"][1]["byteOffset"]] = 2
        g = diff(edit)["skin"]
        self.assertFalse(g["binding_only"])
        self.assertEqual(g["changes"][0]["changed_rows"], 1)
        def remap(d, blob):
            d["skins"][0]["joints"].append(7)
            struct.pack_into("<3H", blob, d["bufferViews"][5]["byteOffset"], 3, 2, 0)
        g = diff(remap)["skin"]
        self.assertFalse(g["binding_only"])
        self.assertIn("拓扑", g["changes"][0]["note"])

    def test_used_inverse_bind_matrices_stay_prominent(self):
        def edit(d, blob):
            d["skins"][0]["inverseBindMatrices"] = len(d["accessors"])
            d["accessors"].append(dict(bufferView=len(d["bufferViews"]), count=5, type="MAT4", componentType=5126))
            d["bufferViews"].append(dict(buffer=0, byteOffset=len(blob), byteLength=320))
            blob.extend(struct.pack("<16f", *([2, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])) * 5)
            d["buffers"][0]["byteLength"] = len(blob)
        g = diff(edit)["skin"]
        self.assertFalse(g["binding_only"])
        self.assertIn("leftHand", g["changes"][0]["changed_bind_matrices"])
        self.assertEqual(g["changes"][0]["changed_rows"], 0)
