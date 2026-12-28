# SAMPLE test forms

Twelve original fillable PDFs made by `make_forms.py`. Each stands in for a form the company will load itself (its licensed AIA or
other publisher's copy, the owner's form, or the agent's certificate). They hold the same kinds of information, in plain labels.
They are **not** copies: no publisher's wording, layout or numbering is used, and they must never go on a real bid.

Test them: `cd ../harness && ~/hv/bin/python sample_forms.py <bid uuid> "<bid type>"` (upload, map, publish, fill, read back).

At deployment: upload the real form in Administration, Form mapper; map it once; publish it; then open the SAMPLE form there and
press **Remove from use**. Fills already made stay on their bids.
