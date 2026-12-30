"""Machine learning: delivery-delay regression and quality-risk classification.

Rules this module follows (section 7 and 8 of the project specification):
* Every feature is computed "as of" the order date. History only includes orders already delivered/inspected before that day.
* Training uses orders whose outcome was known before the test period started; the test period is the most recent one.
* The algorithm is chosen on validation folds inside the training period; test data is only used for the final report.
* Every model is compared with simple baselines. If the model does not beat the baseline, the application uses the baseline.
"""
import hashlib, json, math, os
from itertools import combinations
from datetime import timedelta
import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor, RandomForestClassifier
from sklearn.linear_model import Ridge, LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score, precision_recall_fscore_support, confusion_matrix, average_precision_score, roc_auc_score, brier_score_loss
from ..util import today, now, pdate, iso

FEATURES = [("category", "Product category"), ("quantity_ratio", "Order size vs usual"), ("order_value", "Order value"), ("lead_time", "Promised lead time"),
            ("price_ratio", "Price vs usual"), ("month", "Month of order"), ("hist_delay", "Vendor average delay"), ("hist_ontime", "Vendor on-time rate"),
            ("recent_delay", "Vendor delay, last 5"), ("hist_fail", "Vendor failed checks"), ("open_orders", "Vendor open orders")]
NAMES = [f for f, _ in FEATURES]
LABEL = dict(FEATURES)
MIN_DELAY_ROWS, MIN_QUALITY_ROWS, MIN_FAILS = 100, 200, 30
SHRINK = 5  # a new vendor starts at the all-vendor average and moves to its own as orders accumulate


def _ord(col):
    return np.array([d.toordinal() if (d := pdate(v)) else np.nan for v in col], float)


class History:
    """Answers: what was known about this vendor / item on day t?"""

    def __init__(self, db, fail_pct):
        o = pd.DataFrame(db.q("""SELECT p.id, p.vendor_id, p.item_id, i.category_id, p.quantity, p.unit_price, p.order_value, p.order_date, p.promised_date, p.actual_date, p.status
                                 FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE p.order_date IS NOT NULL AND p.promised_date IS NOT NULL AND p.status<>'Cancelled'"""),
                         columns="id vendor_id item_id category_id quantity unit_price order_value order_date promised_date actual_date status".split())
        n = pd.DataFrame(db.q("SELECT po_id, MAX(inspection_date) AS idate, SUM(inspected_qty) AS ins, SUM(rejected_qty) AS rej FROM inspections GROUP BY po_id"), columns=["po_id", "idate", "ins", "rej"])
        for c in ("order_date", "promised_date", "actual_date"):
            o[c[:-5]] = _ord(o[c])
        o = o.merge(n, left_on="id", right_on="po_id", how="left").sort_values(["order", "id"]).reset_index(drop=True)
        o["done"] = (o.status == "Completed") & o.actual.notna()
        o["delay"] = np.where(o.done, o.actual - o.promised, np.nan)
        o["insp"] = _ord(o.idate)
        ins, rej = o.ins.astype(float).fillna(0).to_numpy(), o.rej.astype(float).fillna(0).to_numpy()
        o["fail"] = np.where(o.done & (ins > 0), (rej / np.where(ins > 0, ins, 1) * 100 > fail_pct).astype(float), np.nan)
        self.o = o
        def seq(df, by, day, val):
            return {k: (g[day].to_numpy(float), np.concatenate([[0], np.cumsum(g[val].to_numpy(float))]), g[val].to_numpy(float)) for k, g in df.sort_values(day).groupby(by)}
        d = o[o.done].assign(all=0, ok=lambda x: (x.delay <= 0).astype(float))
        f = o[o.fail.notna() & o.insp.notna()].assign(all=0)
        self.delay, self.gdelay = seq(d, "vendor_id", "actual", "delay"), seq(d, "all", "actual", "delay").get(0)
        self.ok, self.gok = seq(d, "vendor_id", "actual", "ok"), seq(d, "all", "actual", "ok").get(0)
        self.fail, self.gfail = seq(f, "vendor_id", "insp", "fail"), seq(f, "all", "insp", "fail").get(0)
        self.opens = {k: (np.sort(g.order.to_numpy(float)), np.sort(g.actual.fillna(np.inf).to_numpy(float))) for k, g in o.groupby("vendor_id")}
        self.items = {k: (g.order.to_numpy(float), g.quantity.to_numpy(float), g.unit_price.to_numpy(float)) for k, g in o.groupby("item_id")}

    @staticmethod
    def _mean(own, glob, t, default):
        g = default
        if glob is not None:
            i = np.searchsorted(glob[0], t)          # strictly before t
            if i: g = glob[1][i] / i
        if own is None: return g
        i = np.searchsorted(own[0], t)
        return (own[1][i] + SHRINK * g) / (i + SHRINK)

    def features(self, vendor_id, item_id, category_id, quantity, unit_price, lead, t):
        hd = self._mean(self.delay.get(vendor_id), self.gdelay, t, 0.0)
        rec = hd
        if vendor_id in self.delay:
            d, _, v = self.delay[vendor_id]; i = np.searchsorted(d, t)
            if i: rec = float(v[max(0, i - 5):i].mean())
        op = 0
        if vendor_id in self.opens:
            a, b = self.opens[vendor_id]; op = int(np.searchsorted(a, t) - np.searchsorted(b, t))
        qr = pr = 1.0
        if item_id in self.items:
            d, q, p = self.items[item_id]; i = np.searchsorted(d, t)
            if i: qr, pr = quantity / max(np.median(q[:i]), 1e-9), unit_price / max(np.median(p[:i]), 1e-9)
        from datetime import date
        return dict(category=int(category_id), quantity_ratio=float(qr), order_value=float(quantity * unit_price), lead_time=float(lead), price_ratio=float(pr), month=date.fromordinal(int(t)).month,
                    hist_delay=float(hd), hist_ontime=float(self._mean(self.ok.get(vendor_id), self.gok, t, .5)), recent_delay=rec,
                    hist_fail=float(self._mean(self.fail.get(vendor_id), self.gfail, t, .1)), open_orders=max(0, op))

    def table(self):
        o = self.o
        x = pd.DataFrame([self.features(r.vendor_id, r.item_id, r.category_id, r.quantity, r.unit_price, r.promised - r.order, r.order) for r in o.itertuples()], columns=NAMES)
        return pd.concat([x, o[["id", "order", "promised", "actual", "insp", "delay", "fail"]]], axis=1)


class Encoder:
    """Plain numeric matrix: one-hot category, month as a circle, logs for skewed amounts."""

    def __init__(self, cats):
        self.cats = sorted(int(c) for c in cats)
        n = len(self.cats)
        self.groups = [list(range(n))] + [[n], [n + 1], [n + 2], [n + 3], [n + 4, n + 5]] + [[n + 6 + i] for i in range(5)]

    def __call__(self, df):
        a = [(df.category.to_numpy() == c).astype(float) for c in self.cats]
        m = df.month.to_numpy(float) / 12 * 2 * np.pi
        a += [np.log(df.quantity_ratio.clip(lower=1e-3)), np.log1p(df.order_value), df.lead_time, df.price_ratio, np.sin(m), np.cos(m), df.hist_delay, df.hist_ontime, df.recent_delay, df.hist_fail, df.open_orders]
        return np.column_stack([np.asarray(c, float) for c in a])


def regressors():
    return {"Random Forest": RandomForestRegressor(160, min_samples_leaf=6, max_features=.5, random_state=7, n_jobs=1),
            "Gradient Boosting": GradientBoostingRegressor(n_estimators=130, max_depth=3, learning_rate=.05, subsample=.8, min_samples_leaf=10, loss="huber", random_state=7),
            "Ridge Regression": make_pipeline(StandardScaler(), Ridge(3.0))}


def classifiers():
    return {"Random Forest": RandomForestClassifier(200, min_samples_leaf=10, max_features=.5, random_state=7, n_jobs=1),
            "Logistic Regression": make_pipeline(StandardScaler(), LogisticRegression(C=.3, max_iter=2000))}


def predict_raw(model, X, kind):
    return model.predict_proba(X)[:, 1] if kind == "quality" else model.predict(X)


def time_split(df, known, q=.75):
    """Test = the latest quarter of orders. Training rows must have a known outcome before the test period begins."""
    cut = np.quantile(df.order, q)
    return df[(df.order < cut) & (df[known] < cut)], df[df.order >= cut], cut


def _folds(tr, known):
    for a, b in ((.45, .63), (.63, .81), (.81, 1.01)):
        lo, hi = np.quantile(tr.order, a), np.quantile(tr.order, min(b, 1)) + (b > 1)
        f, v = tr[(tr.order < lo) & (tr[known] < lo)], tr[(tr.order >= lo) & (tr.order < hi)]
        if len(f) >= 30 and len(v) >= 10: yield f, v


def best_threshold(y, p):
    grid = np.unique(np.quantile(p, np.linspace(.3, .98, 60)))
    f = [precision_recall_fscore_support(y, p >= g, average="binary", zero_division=0)[2] for g in grid]
    return float(grid[int(np.argmax(f))])


def _cls(y, p, th):
    pr, rc, f1, _ = precision_recall_fscore_support(y, p >= th, average="binary", zero_division=0)
    return dict(precision=pr, recall=rc, f1=f1, avg_precision=average_precision_score(y, p), roc_auc=roc_auc_score(y, p) if 0 < y.sum() < len(y) else None, brier=brier_score_loss(y, np.clip(p, 0, 1)),
                threshold=th, confusion=confusion_matrix(y, p >= th, labels=[0, 1]).tolist())


def _month(o):
    from datetime import date
    return date.fromordinal(int(o)).strftime("%Y-%m")


def train(db, folder, kind):
    """Trains, evaluates, stores and activates one model. Returns (ok, message)."""
    s = db.settings()
    h = History(db, float(s["quality_fail_pct"]))
    t = h.table()
    target, known = ("delay", "actual") if kind == "delay" else ("fail", "insp")
    # recent orders that are still open would make the test set look too good, so only "mature" orders are used
    df = t[t[target].notna() & t[known].notna() & (t.promised <= today().toordinal() - 21)].sort_values("order")
    if kind == "delay" and len(df) < MIN_DELAY_ROWS:
        return False, f"Delay model not trained: {len(df)} completed orders found, this project asks for at least {MIN_DELAY_ROWS}. Historical averages are shown instead."
    if kind == "quality" and (len(df) < MIN_QUALITY_ROWS or df.fail.sum() < MIN_FAILS):
        return False, f"Quality model not trained: {len(df)} inspected orders with {int(df.fail.sum())} failures found, this project asks for {MIN_QUALITY_ROWS} and {MIN_FAILS}. Quality history is shown instead."
    tr, te, cut = time_split(df, known)
    enc = Encoder(df.category.unique())
    y = lambda d: d[target].to_numpy(float)
    mk = regressors if kind == "delay" else classifiers
    folds = list(_folds(tr, known))
    if not folds or len(te) < 15 or (kind == "quality" and (len(set(y(te))) < 2 or any(len(set(y(f))) < 2 or len(set(y(v))) < 2 for f, v in folds))):
        return False, f"{kind.title()} model not trained: the records do not cover a long enough period for a time-based test."
    cv, oof = {}, {}
    for name in mk():
        ps, ys = [], []
        for f, v in folds:
            m = mk()[name].fit(enc(f), y(f)); ps.append(predict_raw(m, enc(v), kind)); ys.append(y(v))
        ps, ys = np.concatenate(ps), np.concatenate(ys)
        cv[name] = float(mean_absolute_error(ys, ps) if kind == "delay" else average_precision_score(ys, ps)); oof[name] = (ys, ps)
    algo = (min if kind == "delay" else max)(cv, key=cv.get)
    ys, ps = oof[algo]
    model = mk()[algo].fit(enc(tr), y(tr))
    p, yt = predict_raw(model, enc(te), kind), y(te)
    met = dict(cv=cv, test_from=iso(_d(cut)), test_to=iso(_d(te.order.max())), train_from=iso(_d(tr.order.min())), purged=int(len(df) - len(tr) - len(te)))
    months = [_month(o) for o in te.order]
    if kind == "delay":
        lo, hi = np.quantile(ys - ps, [.1, .9])
        base = {"Average of all past orders": np.full(len(te), y(tr).mean()), "Vendor's own past average": te.hist_delay.to_numpy()}
        res = lambda q: dict(mae=mean_absolute_error(yt, q), rmse=math.sqrt(mean_squared_error(yt, q)), r2=r2_score(yt, q))
        met.update(model=res(p), baselines={k: res(v) for k, v in base.items()}, band=[float(lo), float(hi)], coverage=float(np.mean((yt >= p + lo) & (yt <= p + hi)) * 100))
        bname = min(met["baselines"], key=lambda k: met["baselines"][k]["mae"])
        bp = base[bname]
        diff = np.abs(yt - bp) - np.abs(yt - p)
        rng = np.random.default_rng(1)
        boots = [diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(1000)]
        met.update(best_baseline=bname, gain=float(diff.mean()), gain_ci=[float(x) for x in np.quantile(boots, [.025, .975])])
        use = met["model"]["mae"] < met["baselines"][bname]["mae"]
        met["by_month"] = [dict(month=m, model=float(np.abs(yt - p)[i].mean()), baseline=float(np.abs(yt - bp)[i].mean()), n=int(i.sum())) for m in sorted(set(months)) for i in [np.array(months) == m]]
        met["scatter"] = [[round(float(a), 1), int(b)] for a, b in list(zip(p, yt))[:300]]
        extra = dict(band=[float(lo), float(hi)])
        score = lambda q: -mean_absolute_error(yt, q)
    else:
        # a warning must mean clearly more than the usual rate, so the limit is never below 1.25 x the training rate
        floor = 1.25 * float(y(tr).mean())
        th = max(floor, best_threshold(ys, ps))
        vb = np.concatenate([v.hist_fail.to_numpy() for _, v in folds])
        base = _cls(yt, te.hist_fail.to_numpy(), max(floor, best_threshold(ys, vb)))
        met.update(model=_cls(yt, p, th), baselines={"Vendor's own past failure rate": base}, best_baseline="Vendor's own past failure rate", base_rate=float(yt.mean()), definition=f"rejected quantity above {float(s['quality_fail_pct']):g}% of inspected quantity")
        use = met["model"]["avg_precision"] > base["avg_precision"]
        rng, bs, boots = np.random.default_rng(1), te.hist_fail.to_numpy(), []
        for _ in range(500):
            i = rng.integers(0, len(yt), len(yt))
            if 0 < yt[i].sum() < len(i): boots.append(average_precision_score(yt[i], p[i]) - average_precision_score(yt[i], bs[i]))
        met.update(gain=met["model"]["avg_precision"] - base["avg_precision"], gain_ci=[float(x) for x in np.quantile(boots, [.025, .975])])
        met["by_month"] = [dict(month=m, model=float(p[i].mean() * 100), baseline=float(yt[i].mean() * 100), n=int(i.sum())) for m in sorted(set(months)) for i in [np.array(months) == m]]
        extra = dict(threshold=th if use else base["threshold"], base_rate=float(y(df).mean()))
        score = lambda q: average_precision_score(yt, q)
    # permutation importance on the test period, one business feature at a time
    rng, X = np.random.default_rng(3), enc(te)
    imp = {}
    for (f, lab), g in zip(FEATURES, enc.groups):
        drops = []
        for _ in range(4):
            Z = X.copy(); Z[:, g] = X[rng.permutation(len(X))][:, g]; drops.append(score(p) - score(predict_raw(model, Z, kind)))
        imp[lab] = float(np.mean(drops))
    met.update(importance=imp, use_model=bool(use))
    final = mk()[algo].fit(enc(df), y(df))       # deployed model: same recipe, refitted on all usable records
    X = enc(df)
    bg = X[np.random.default_rng(5).choice(len(X), min(24, len(X)), replace=False)]
    ver = f"{kind}-{now().replace('-', '').replace(' ', '-').replace(':', '')}-{(db.val('SELECT MAX(id) FROM model_versions') or 0) + 1}"
    os.makedirs(folder, exist_ok=True)
    joblib.dump(dict(model=final, enc=enc, bg=bg, algo=algo, use=bool(use), version=ver, kind=kind, **extra), os.path.join(folder, ver + ".joblib"))
    dv = "data-" + hashlib.sha256(pd.util.hash_pandas_object(df[NAMES + [target]]).to_numpy().tobytes()).hexdigest()[:10]
    db.x("UPDATE model_versions SET active=0 WHERE model_type=?", [kind])
    db.insert("model_versions", version=ver, model_type=kind, algorithm=algo, trained_at=now(), dataset_version=dv, n_train=len(tr), n_test=len(te), metrics_json=json.dumps(met), file_path=ver + ".joblib", active=1)
    db.commit()
    return True, f"{kind.title()} model trained with {algo}. " + ("It beat the baseline on the test period and is now in use." if use else "It did not beat the simple baseline, so the application will use the baseline.")


def _d(o):
    from datetime import date
    return date.fromordinal(int(o))


_cache = {}


def load(db, folder, kind):
    r = db.one("SELECT * FROM model_versions WHERE model_type=? AND active=1", [kind])
    if not r: return None
    path = os.path.join(folder, os.path.basename(r["file_path"]))
    if path not in _cache:
        try: _cache[path] = joblib.load(path)
        except Exception: return None        # missing file or different scikit-learn version: Model Monitoring asks for a retrain
    return _cache[path]


def risk_delay(d, s):
    return "High" if d > float(s["delay_high"]) else "Medium" if d > float(s["delay_medium"]) else "Low"


def predict(db, folder, orders, s=None, hist=None):
    """orders: dicts with vendor_id,item_id,category_id,quantity,unit_price,lead. Uses only what is known today."""
    s = s or db.settings()
    if not orders: return []
    h = hist or History(db, float(s["quality_fail_pct"]))
    t = today().toordinal()
    df = pd.DataFrame([h.features(o["vendor_id"], o["item_id"], o["category_id"], o["quantity"], o["unit_price"], o["lead"], o.get("asof", t)) for o in orders], columns=NAMES)
    D, Q = load(db, folder, "delay"), load(db, folder, "quality")
    out = []
    dp = D["model"].predict(D["enc"](df)) if D and D["use"] else df.hist_delay.to_numpy()
    qp = Q["model"].predict_proba(Q["enc"](df))[:, 1] if Q and Q["use"] else df.hist_fail.to_numpy() if Q else None
    for i, o in enumerate(orders):
        n = len(h.delay.get(o["vendor_id"], ([],))[0])
        r = dict(delay=float(dp[i]), source=(D["algo"] if D and D["use"] else "Historical average"), risk=risk_delay(dp[i], s), history=n, features=df.iloc[i].to_dict(), low=None, high=None, q=None, q_risk=None, q_source=None)
        if D and D["use"]: r.update(low=r["delay"] + D["band"][0], high=r["delay"] + D["band"][1])
        if Q:
            r.update(q=float(qp[i]) * 100, q_risk="High" if qp[i] >= Q["threshold"] else "Medium" if qp[i] >= Q["base_rate"] else "Low", q_source=Q["algo"] if Q["use"] else "Historical failure rate")
        out.append(r)
    return out


def explain(db, folder, features, kind):
    """Exact Shapley values (the quantity the SHAP library estimates) for the 11 business features, against a background sample.
    base + sum(contributions) = prediction. They describe the model, not cause and effect."""
    M = load(db, folder, kind)
    if not M or not M["use"]: return None
    x, bg, groups, n = M["enc"](pd.DataFrame([features]))[0], M["bg"], M["enc"].groups, len(FEATURES)
    masks = np.arange(1 << n)
    on = ((masks[:, None] >> np.arange(n)) & 1).astype(bool)
    col = np.zeros((len(masks), len(x)), bool)
    for j, g in enumerate(groups): col[:, g] = on[:, [j]]
    X = np.where(col[:, None, :], x, bg[None, :, :]).reshape(-1, len(x))
    v = predict_raw(M["model"], X, kind).reshape(len(masks), -1).mean(1)
    size = on.sum(1)
    w = np.array([math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n) for k in range(n)] + [0])
    k = 100 if kind == "quality" else 1
    phi = []
    for j in range(n):
        off = masks[~on[:, j]]
        phi.append(float((w[size[off]] * (v[off | (1 << j)] - v[off])).sum()) * k)
    items = [dict(feature=LABEL[f], value=features[f], key=f, effect=p) for f, p in zip(NAMES, phi)]
    items.sort(key=lambda r: -abs(r["effect"]))
    return dict(base=float(v[0]) * k, prediction=float(v[-1]) * k, items=items, algo=M["algo"])


def data_quality(db):
    """Checks listed in section 7: missing values, duplicates, name variants, date errors, outliers."""
    import difflib, re
    out = []
    add = lambda name, n, why, ex="": out.append(dict(name=name, n=n, why=why, examples=ex))
    r = db.q("SELECT code FROM purchase_orders WHERE status='Completed' AND (actual_date IS NULL OR promised_date IS NULL OR order_date IS NULL)")
    add("Completed orders with a missing date", len(r), "Delay cannot be calculated for these orders", ", ".join(x["code"] for x in r[:5]))
    r = db.q("SELECT code FROM purchase_orders WHERE promised_date<order_date OR actual_date<order_date")
    add("Dates in the wrong order", len(r), "Delivery or promise is earlier than the order date", ", ".join(x["code"] for x in r[:5]))
    r = db.q("SELECT code FROM purchase_orders WHERE quantity<=0 OR unit_price<=0")
    add("Zero or negative quantity or price", len(r), "Likely a data-entry error", ", ".join(x["code"] for x in r[:5]))
    r = db.q("SELECT MIN(code) AS code, COUNT(*) AS n FROM purchase_orders WHERE order_date IS NOT NULL GROUP BY vendor_id, item_id, quantity, unit_price, order_date HAVING COUNT(*)>1")
    add("Possible duplicate orders", len(r), "Same vendor, item, quantity, price and date", ", ".join(x["code"] for x in r[:5]))
    n = [v["name"] for v in db.q("SELECT name FROM vendors")]
    k = [re.sub(r"\b(pvt|ltd|private|limited|co|company|llp|inc)\b|[^a-z0-9]", "", x.lower()) for x in n]
    pairs = [f"{n[i]} / {n[j]}" for i in range(len(n)) for j in range(i) if difflib.SequenceMatcher(None, k[i], k[j]).ratio() > .9]
    add("Vendor names that look alike", len(pairs), "One vendor may be stored twice, which splits its history", "; ".join(pairs[:3]))
    d = [(x["code"], (pdate(x["actual_date"]) - pdate(x["promised_date"])).days) for x in db.q("SELECT code, actual_date, promised_date FROM purchase_orders WHERE status='Completed' AND actual_date IS NOT NULL AND promised_date IS NOT NULL")]
    big = [c for c, x in d if abs(x) > 60]
    add("Delay larger than 60 days", len(big), "Check whether these are real or typing errors", ", ".join(big[:5]))
    r = db.val("SELECT COUNT(*) FROM purchase_orders p WHERE p.status='Completed' AND NOT EXISTS (SELECT 1 FROM inspections n WHERE n.po_id=p.id)")
    add("Completed orders without an inspection", r, "These orders cannot be used for the quality model")
    return out
