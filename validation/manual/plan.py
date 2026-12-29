from reportlab.pdfgen import canvas

F = 9  # points per foot at 1/8" = 1'-0"


def make(path, rev):
    c = canvas.Canvas(path, pagesize=(1224, 792))
    c.setTitle("SAMPLE M-101 Mechanical plan rev %s" % rev)
    ox, oy = 90, 150
    P = lambda x, y: (ox + x * F, oy + y * F)

    def line(a, b, w=1, d=None):
        c.setLineWidth(w)
        c.setDash(*(d or ([], 0)))
        c.line(*P(*a), *P(*b))
        c.setDash()

    def rect(x, y, w, h, lw=1, fill=0):
        c.setLineWidth(lw)
        c.rect(*P(x, y), w * F, h * F, stroke=1, fill=fill)

    def t(x, y, s, size=9, b=False, center=False):
        c.setFont("Helvetica-Bold" if b else "Helvetica", size)
        (c.drawCentredString if center else c.drawString)(*P(x, y), s)

    c.setLineWidth(1.5)
    c.rect(24, 24, 1176, 744)
    # building 90 x 60 ft
    rect(0, 0, 90, 60, 4)
    line((40, 0), (40, 24), 3)
    line((0, 24), (90, 24), 3)
    line((0, 33), (90, 33), 3)
    line((50, 33), (50, 60), 3)
    # doors as gaps
    c.setStrokeColorRGB(1, 1, 1)
    for a, b in (
        ((18, 24), (21, 24)),
        ((60, 24), (63, 24)),
        ((22, 33), (25, 33)),
        ((70, 33), (73, 33)),
    ):
        line(a, b, 5)
    c.setStrokeColorRGB(0, 0, 0)
    t(20, 3, "EXAM ROOM 101", 11, True, True)
    t(65, 3, "LAB 102", 11, True, True)
    t(25, 56, "OFFICE 103", 11, True, True)
    t(70, 56, "STORAGE 104", 11, True, True)
    t(3, 25, "CORRIDOR", 9, True)
    # shaft in storage
    rect(76, 46, 10, 8, 2)
    line((76, 46), (86, 54), 0.7)
    line((76, 54), (86, 46), 0.7)
    t(81, 44, "SHAFT", 7, False, True)
    # duct main in corridor: 80 ft centre line, drawn double
    for y in (29.2, 30.8):
        line((5, y), (85, y), 1.3)
    line((5, 29.2), (5, 30.8), 1.3)
    line((85, 29.2), (85, 30.8), 1.3)
    t(33, 31.3, "24x12 SA MAIN", 8)
    # diffusers CD-1
    dif = [(10, 12), (30, 12), (52, 12), (78, 12), (12, 46), (38, 46), (58, 46), (68, 38)]
    for x, y in dif:
        rect(x - 1, y - 1, 2, 2, 1.2)
        line((x - 1, y - 1), (x + 1, y + 1), 0.7)
        line((x - 1, y + 1), (x + 1, y - 1), 0.7)
        t(x + 1.5, y - 0.4, "CD-1", 7)
        line((x, 29.2 if y < 29 else 30.8), (x, y + 1 if y < 29 else y - 1), 0.8, ([4, 3], 0))
    # hot water run with two bends: 20 + 10 + 20 ft
    c.setStrokeColorRGB(0.2, 0.2, 0.2)
    for a, b in (((44, 20), (64, 20)), ((64, 20), (64, 10)), ((64, 10), (84, 10))):
        line(a, b, 1.6, ([9, 3, 2, 3], 0))
    c.setStrokeColorRGB(0, 0, 0)
    t(47, 20.8, '1-1/2" HWS', 8)
    # curved flexible run in office: quarter circle radius 10
    c.setLineWidth(1.4)
    x0, y0 = P(12, 36)
    c.arc(x0 - 10 * F, y0 - 0 * F, x0 + 10 * F, y0 + 20 * F, 270, 90)
    t(23, 38, "CURVED CHASE", 7)
    # equipment pad outside: 20 x 10
    rect(95, 4, 20, 10, 1.5)
    t(105, 8.5, "PAD 6 IN THICK", 8, False, True)
    if rev == "1":
        rect(95, 17, 8, 6, 1.5)
        t(99, 19.5, "CU-2", 8, True, True)
        x, y = 84, 46
        t(86, 17, "ADDED 12x12 EA", 0.1)
        line((55, 17), (55, 5), 1.4, ([6, 2], 0))
        t(56, 6, "NEW 12x12 EA", 8)
    # written dimension 40'-0"
    line((0, -3), (40, -3), 0.8)
    [line((x, -4), (x, -1), 0.8) for x in (0, 40)]
    t(20, -2.6, "40'-0\"", 9, False, True)
    line((-3, 33), (-3, 60), 0.8)
    [line((-4, y), (-1, y), 0.8) for y in (33, 60)]
    c.saveState()
    c.translate(*P(-3.6, 46.5))
    c.rotate(90)
    c.setFont("Helvetica", 9)
    c.drawCentredString(0, 0, "27'-0\"")
    c.restoreState()
    # detail at 1/4" = 1'-0" (18 points a foot)
    c.setLineWidth(1)
    c.rect(945, 430, 225, 210)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(955, 622, "DETAIL 3  PIPE SUPPORT")
    c.setFont("Helvetica", 8)
    c.drawString(955, 610, 'SCALE: 1/4" = 1\'-0"')
    c.setLineWidth(2)
    c.line(975, 500, 1155, 500)
    c.line(975, 500, 975, 560)
    c.line(1155, 500, 1155, 560)
    c.setLineWidth(0.8)
    c.line(975, 475, 1155, 475)
    c.line(975, 470, 975, 482)
    c.line(1155, 470, 1155, 482)
    c.setFont("Helvetica", 9)
    c.drawCentredString(1065, 463, "10'-0\"")
    # title block
    c.setLineWidth(1.2)
    c.rect(945, 30, 249, 100)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(955, 110, "SAMPLE CLINIC HVAC UPGRADE")
    c.setFont("Helvetica", 9)
    for i, s in enumerate(
        [
            "SHEET M-101   MECHANICAL PLAN",
            'SCALE: 1/8" = 1\'-0"',
            "REVISION: %s   DATE: 2026-12-%s" % (rev, "01" if rev == "0" else "15"),
            "SAMPLE - INVENTED DRAWING FOR TRAINING",
        ]
    ):
        c.drawString(955, 94 - i * 14, s)
    c.drawString(955, 400, "LEGEND")
    c.rect(955, 380, 14, 14)
    c.line(955, 380, 969, 394)
    c.line(955, 394, 969, 380)
    c.drawString(976, 383, "CD-1  SAMPLE ceiling diffuser")
    c.showPage()
    c.save()


make("SAMPLE_M-101_Rev0.pdf", "0")
make("SAMPLE_M-101_Rev1.pdf", "1")
