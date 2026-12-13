"""Tests for compiled module."""

from itertools import pairwise

import pytest

from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.model.body import Body
from kinforge.model.joint import Joint


class TestCompiledModel:
    """Tests for CompiledModel."""

    def test_graph_method(self):
        """Test that graph() method creates and validates graph."""
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        joints = {
            "j1": Joint(
                name="j1",
                type="revolute",
                parent="base",
                child="link1",
                axis=(0.0, 0.0, 1.0),
            )
        }
        model = CompiledModel(
            bodies=bodies,
            joints=joints,
            frames={},
            instances={},
        )
        graph = model.graph()
        assert graph.bodies == bodies
        assert graph.joints == joints

    def test_graph_method_invalid_raises(self):
        """Test that graph() method raises on invalid model."""
        bodies = {
            "base": Body(name="base", mass=1.0),
            "link1": Body(name="link1", mass=1.0),
        }
        # Invalid joint - parent doesn't exist
        joints = {
            "j1": Joint(
                name="j1",
                type="revolute",
                parent="nonexistent",
                child="link1",
                axis=(0.0, 0.0, 1.0),
            )
        }
        model = CompiledModel(
            bodies=bodies,
            joints=joints,
            frames={},
            instances={},
        )
        with pytest.raises(ValueError):
            model.graph()


class TestCompiledInstance:
    """Tests for CompiledInstance."""

    def test_compiled_instance_defaults(self):
        """Test CompiledInstance with defaults."""
        inst = CompiledInstance(
            name="robot",
            namespace=None,
            root_body="base",
        )
        assert inst.name == "robot"
        assert inst.namespace is None
        assert inst.root_body == "base"
        assert inst.pose is None
        assert inst.initial_joints is None

    def test_compiled_instance_with_all_fields(self):
        """Test CompiledInstance with all fields."""
        from kinforge.model.instance import Pose as InstancePose

        pose = InstancePose(xyz=(1.0, 2.0, 3.0), rpy=(0.0, 0.0, 1.57))
        inst = CompiledInstance(
            name="robot",
            namespace="ns",
            root_body="base",
            pose=pose,
            initial_joints={"j1": 0.5},
        )
        assert inst.name == "robot"
        assert inst.namespace == "ns"
        assert inst.root_body == "base"
        assert inst.pose == pose
        assert inst.initial_joints == {"j1": 0.5}


def _forest(names, edges):
    return CompiledModel(
        bodies={name: Body(name=name) for name in names},
        joints={
            f"edge{i}": Joint(name=f"edge{i}", type="fixed", parent=parent, child=child)
            for i, (parent, child) in enumerate(edges)
        },
        frames={},
        instances={},
    )


@pytest.mark.parametrize(
    "names,edges,witness",
    [
        ("AB", ["AB", "BA"], "A -[edge0]-> B -[edge1]-> A"),
        ("ABCD", ["AB", "CD", "DC"], "C -[edge1]-> D -[edge2]-> C"),
        ("AB", ["BB"], "B -[edge0]-> B"),
    ],
)
def test_rootless_components(names, edges, witness):
    with pytest.raises(ValueError, match="Cycle detected") as exc:
        _forest(names, edges).graph()
    assert witness in str(exc.value)


@pytest.mark.parametrize(
    "edges,reason",
    [
        (["AB", "AC", "BD", "CD"], "Multiple parents.*D.*edge2.*edge3"),
        (["AB", "AB"], "Duplicate edge.*A.*B.*edge0.*edge1"),
    ],
)
def test_invalid_tree_edges(edges, reason):
    with pytest.raises(ValueError, match=reason):
        _forest("ABCD", edges).graph()


def test_disjoint_trees_in_reverse_declaration_order():
    graph = _forest("DCBA", ["AB", "CD"]).graph()
    assert graph.roots() == ["C", "A"]


def test_deep_chain_scans_joints_once():
    class CountingJoints(dict):
        scanned = 0

        def values(self):
            for joint in super().values():
                self.scanned += 1
                yield joint

    names = [str(i) for i in range(10_000)]
    model = _forest(names, pairwise(names))
    counted = CountingJoints(model.joints)
    model.joints = counted
    graph = model.graph()
    assert counted.scanned == 9_999
    assert graph.roots() == ["0"]
