# Five-minute demo script

## Before

Run `.\scripts\dev.ps1 reset` and wait for `READY`, `Vision: ON` and Ollama running. Open `http://127.0.0.1:5199/dev-login.html`.

## 0:00-1:00 - Sign in and open the command centre

Choose **Admin**. Open **Cases** and show S1-S5 loading from code. Open one case and point out that agents and tools are visible.

## 1:00-2:00 - Real vision

Open **Shelf photos**. Upload `D:\SalonOS\datasets\shelf_v1\detector_v1\images\val\photo_IMG_20261114_130031.jpg`. Show queued -> processed, model version and observation. The photo produced 4 units in the Shampoo shelf zone against 40 in the ledger.

## 2:00-3:00 - Approval boundary

Open S1 and its proposal. Point out that stock did not change before approval. Approve as the Admin. Enter a person's verified count, for example 4, and execute. Show the adjustment movement.

## 3:00-4:00 - Agent routing

Open S2-S5 cases. Show code facts, agent/tool traces and pending proposals. If model drafts are present, label them as drafts. If Ollama is unavailable, stop and continue with code facts.

## 4:00-5:00 - Safety and close

Show that no proposal executes by itself, the approver holds the required permission, and the system records audit/execution. State the honest result: 73.1% grid zones within +/-1 against a 90% target on 13 photos. End on the next safe improvement: independent photos and licence confirmation.

