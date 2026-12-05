/* ES5 read-only capability probe. No document, login, license or filesystem operations. */
(function () {
    var report = {
        AddHorizPanel: typeof AddHorizPanel,
        AddFrontPanel: typeof AddFrontPanel,
        AddVertPanel: typeof AddVertPanel,
        Action: typeof Action,
        Model: typeof Model
    };
    var payload = "BAZIS_REVIEW_API " + JSON.stringify(report);
    if (typeof alert === "function") {
        alert(payload);
    } else if (typeof console !== "undefined" && typeof console.log === "function") {
        console.log(payload);
    }
}());
