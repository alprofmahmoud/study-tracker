// Print app class + window title on every focus change (Plasma 6 API, verify)
workspace.windowActivated.connect(function (w) {
    if (!w) return;
    print("STUDYTRACK|" + w.resourceClass + "|" + w.caption);
});
