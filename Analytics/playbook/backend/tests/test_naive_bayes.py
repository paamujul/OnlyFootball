import pytest

from app.ml.naive_bayes import (
    CategoricalNB,
    at_least,
    bin_index,
    catch_class,
    percentile,
    quantile_edges,
    yard_class,
)


def test_class_functions_top_code():
    assert yard_class(0) == 0
    assert yard_class(99) == 9
    assert yard_class(100) == 10
    assert yard_class(170) == 10
    assert catch_class(8) == 8
    assert catch_class(12) == 8
    assert catch_class(-1) == 0


def test_predict_proba_sums_to_one_and_follows_data():
    X = [(0,)] * 10 + [(1,)] * 10
    y = [0] * 10 + [2] * 10
    nb = CategoricalNB(n_classes=3, n_bins=[2]).fit(X, y)
    p = nb.predict_proba((1,))
    assert len(p) == 3
    assert p.index(max(p)) == 2
    assert sum(p) == pytest.approx(1.0, abs=1e-9)


def test_unseen_combination_is_smoothed():
    X = [(0, 0)] * 5 + [(1, 1)] * 5
    y = [0] * 5 + [1] * 5
    nb = CategoricalNB(n_classes=3, n_bins=[2, 2], alpha=1.0).fit(X, y)
    p = nb.predict_proba((0, 1))
    assert all(v > 0 for v in p)
    assert sum(p) == pytest.approx(1.0, abs=1e-9)


def test_at_least_is_monotone():
    p = [0.1, 0.2, 0.3, 0.4]
    vals = [at_least(p, k) for k in range(len(p) + 1)]
    assert vals[0] == pytest.approx(1.0)
    assert all(a >= b for a, b in zip(vals, vals[1:]))
    assert vals[-1] == 0.0


def test_quantile_edges_and_bin_index():
    edges = quantile_edges(list(range(9)), 3)
    assert len(edges) == 2
    assert edges == pytest.approx([8 / 3, 16 / 3])
    assert bin_index(0, edges) == 0
    assert bin_index(2, edges) == 0
    assert bin_index(edges[0], edges) == 1
    assert bin_index(5, edges) == 1
    assert bin_index(edges[1], edges) == 2
    assert bin_index(100, edges) == 2


def test_percentile_and_errors():
    assert percentile([1, 2, 3, 4], 50) == pytest.approx(2.5)
    assert percentile([5], 95) == 5
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        CategoricalNB(2, [2]).fit([(5,)], [0])
    with pytest.raises(ValueError):
        CategoricalNB(2, [2]).fit([], [])
    assert 0 <= bin_index(3, quantile_edges([1, 1, 1, 1], 3)) <= 2


def test_predict_proba_exact_values():
    # 3 classes, 1 feature with 2 bins, alpha 1. Class 0 -> bin 0 (10 rows),
    # class 1 unseen, class 2 -> bin 1 (10 rows).
    # priors: (10+1)/(20+3)=11/23, 1/23, 11/23
    # class 0 cond: bin0 (10+1)/(10+2)=11/12, bin1 1/12; class 1: 1/2 each;
    # class 2 cond: bin0 1/12, bin1 11/12.
    # x=(0,): 11/23*11/12=121/276, 1/23*1/2=6/276, 11/23*1/12=11/276
    #   total 138/276 = 1/2 -> [121/138, 6/138, 11/138]
    # x=(1,): mirror -> [11/138, 6/138, 121/138]
    X = [(0,)] * 10 + [(1,)] * 10
    y = [0] * 10 + [2] * 10
    nb = CategoricalNB(n_classes=3, n_bins=[2]).fit(X, y)
    assert nb.predict_proba((0,)) == pytest.approx(
        [121 / 138, 6 / 138, 11 / 138], rel=1e-9
    )
    assert nb.predict_proba((1,)) == pytest.approx(
        [11 / 138, 6 / 138, 121 / 138], rel=1e-9
    )


def test_predict_proba_exact_values_bins_differ_from_classes():
    # 2 classes, 3 bins, alpha 1; rows (0)->0, (0)->0, (1)->1.
    # priors: (2+1)/(3+2)=3/5, (1+1)/(3+2)=2/5
    # class 0 counts [2,0,0], denom 2+3=5: bin0 3/5, bin1 1/5
    # class 1 counts [0,1,0], denom 1+3=4: bin0 1/4, bin1 2/4
    # x=(0,): 3/5*3/5=9/25=.36, 2/5*1/4=.1 -> [.36/.46, .1/.46] = [18/23, 5/23]
    # x=(1,): 3/5*1/5=.12, 2/5*1/2=.2 -> [.12/.32, .2/.32] = [3/8, 5/8]
    nb = CategoricalNB(n_classes=2, n_bins=[3]).fit([(0,), (0,), (1,)], [0, 0, 1])
    assert nb.predict_proba((0,)) == pytest.approx([18 / 23, 5 / 23], rel=1e-9)
    assert nb.predict_proba((1,)) == pytest.approx([3 / 8, 5 / 8], rel=1e-9)
