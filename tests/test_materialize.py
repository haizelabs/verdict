import itertools
from typing import Callable

import networkx as nx
import pytest

from verdict import Pipeline
from verdict.core.executor import Node
from verdict.core.primitive import Block, Layer, Unit
from verdict.schema import Schema
from verdict.transform import MapUnit


def with_block_wrap(_from, _to):
    def wrap(a: Callable[[], Node], b: Callable[[], Node]):
        for wrap_a, wrap_b in itertools.product([False, True], repeat=2):
            wrapped_a_instance = (Block() >> a()) if wrap_a else a()
            wrapped_b_instance = (Block() >> b()) if wrap_b else b()

            yield a(), wrapped_a_instance, b(), wrapped_b_instance

    def decorator(func):
        parametrize_args = wrap(_from, _to)

        return pytest.mark.parametrize("a, a_wrapped, b, b_wrapped", parametrize_args)(
            func
        )

    return decorator


@with_block_wrap(Unit, Unit)
def test_unit_to_unit(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(), nx.DiGraph([("a", "b")])
    )


# ================================
# Broadcast
# ================================


# n -> n
@with_block_wrap(
    lambda: Layer([Unit()], 3, outer="broadcast"), lambda: Layer([Unit()], 3)
)
def test_broadcast_to_layer_n_to_n(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph([("a1", "b1"), ("a2", "b2"), ("a3", "b3")]),
    )


# ================================
# Dense
# ================================


# 1 -> n
@with_block_wrap(
    lambda: Layer([Unit()], 1, outer="broadcast"), lambda: Layer([Unit()], 3)
)
def test_broadcast_to_layer_1_to_n(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph([("a", "b1"), ("a", "b2"), ("a", "b3")]),
    )


# n -> 1
@with_block_wrap(lambda: Layer([Unit()], 3), lambda: Layer([Unit()], 1))
def test_broadcast_to_layer_n_to_1(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph([("a1", "b"), ("a2", "b"), ("a3", "b")]),
    )


# n -> 1
@with_block_wrap(lambda: Layer([Unit()], 3, outer="broadcast"), Unit)
def test_broadcast_to_unit(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph([("a1", "b"), ("a2", "b"), ("a3", "b")]),
    )


# n -> k (dense)
@with_block_wrap(
    lambda: Layer([Unit()], 2, outer="broadcast"), lambda: Layer([Unit()], 3)
)
def test_broadcast_to_layer_n_to_k(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph(
            [
                ("a1", "b1"),
                ("a2", "b2"),
                ("a1", "b2"),
                ("a2", "b1"),
                ("a1", "b3"),
                ("a2", "b3"),
            ]
        ),
    )


# ================================
# Chain
# ================================


# n -> 1
@with_block_wrap(lambda: Layer([Unit()], 3, inner="chain"), lambda: Layer([Unit()], 1))
def test_chain_to_layer_n_to_1(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph([("a1", "b"), ("a2", "b"), ("a3", "b"), ("a1", "a2"), ("a2", "a3")]),
    )


# n -> k
@with_block_wrap(lambda: Layer([Unit()], 3, inner="chain"), lambda: Layer([Unit()], 2))
def test_chain_to_dense_n_to_k(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph(
            [
                ("a1", "b1"),
                ("a1", "b2"),
                ("a2", "b1"),
                ("a2", "b2"),
                ("a3", "b1"),
                ("a3", "b2"),
                ("a1", "a2"),
                ("a2", "a3"),
            ]
        ),
    )


# ================================
# Chain + Broadcast
# ================================


# n -> n
@with_block_wrap(
    lambda: Layer([Unit()], 3, inner="chain", outer="broadcast"),
    lambda: Layer([Unit()], 3),
)
def test_chain_broadcast_n_to_n(a, a_wrapped, b, b_wrapped):
    graph = Block() >> a_wrapped >> b_wrapped
    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph(
            [("a1", "b1"), ("a2", "b2"), ("a3", "b3"), ("a1", "a2"), ("a2", "a3")]
        ),
    )


# ================================
# Nested
# ================================


# n -> k
@with_block_wrap(lambda: Unit(), lambda: Unit())
def test_nested_layers(a, a_wrapped, b, b_wrapped):
    graph = Block() >> Layer(Layer(a_wrapped, 1) >> b_wrapped, 2) >> Unit()

    assert nx.vf2pp_is_isomorphic(
        graph.materialize().to_networkx(),
        nx.DiGraph([("a1", "b1"), ("b1", "c"), ("a2", "b2"), ("b2", "c")]),
    )


def named_edges(block):
    return {(a.name, b.name) for a in block.materialize().nodes for b in a.dependents}


def test_reuse_does_not_change_other_graphs():
    a, b, c, d = [Unit(name=name) for name in "abcd"]
    tail = b >> c
    first = a >> tail
    second = a >> d >> tail
    assert named_edges(first) == {("a", "b"), ("b", "c")}
    assert named_edges(second) == {("a", "d"), ("d", "b"), ("b", "c")}
    assert named_edges(tail) == {("b", "c")}


def test_repeated_unit_in_grouped_pipeline(monkeypatch):
    monkeypatch.setenv("VERDICT_NO_LOG", "1")
    increment = MapUnit(lambda x: Schema.of(value=x.value + 1))
    pipeline = Pipeline() >> (increment >> increment) >> increment
    assert len(pipeline.block.materialize().nodes) == 3
    outputs, leaves = pipeline.run(Schema.of(value=0))
    assert sorted(outputs.values()) == [1, 2, 3]
    assert [outputs[key] for key in leaves] == [3]

    pipeline >>= increment
    assert len(pipeline.block.leaf_nodes) == 1


def test_chain_links_nested_block_boundaries():
    a, b, c, d = [Unit(name=name) for name in "abcd"]
    chain = Layer([a >> b, Block() >> Layer(c)], inner="chain", outer="last")
    assert named_edges(chain >> d) == {("a", "b"), ("b", "c"), ("c", "d")}


def test_cumulative_uses_growing_prefixes():
    a, b, c, x, y, z = [Unit(name=name) for name in "abcxyz"]
    graph = Layer([a, b, c], outer="cumulative") >> Layer([x, y, z])
    # An unlabeled graph isomorphism would also accept reversed accumulation.
    assert named_edges(graph) == {
        ("a", "x"),
        ("a", "y"),
        ("b", "y"),
        ("a", "z"),
        ("b", "z"),
        ("c", "z"),
    }
