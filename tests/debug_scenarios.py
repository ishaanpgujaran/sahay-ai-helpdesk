import sys
sys.path.insert(0, ".")
from services.classifier import classify
from services.retrieval import retrieve

msg5 = "My laptop has become very slow lately. Opening applications takes forever."
cat5, label5, score5 = classify(msg5)
print(f"S-05 category: {cat5} (score={score5})")
art5, ret5 = retrieve(msg5, cat5)
art5_id = art5["id"] if art5 else None
print(f"S-05 article: {art5_id} (retrieval={ret5})")

msg11 = "My desk phone display is showing garbled text and I cannot make calls."
cat11, label11, score11 = classify(msg11)
print(f"S-11 category: {cat11} (score={score11})")
art11, ret11 = retrieve(msg11, cat11)
art11_id = art11["id"] if art11 else None
print(f"S-11 article: {art11_id} (retrieval={ret11})")
