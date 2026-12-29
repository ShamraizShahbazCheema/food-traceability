# Blockchain-Based Food Product Traceability System

A web application that records the journey of food from the farm to the shop on a blockchain. Each step is signed by the business that did it, and later changes to a record can be detected. A consumer can scan a QR code and see the full history of a product.

**Course:** Blockchain Technology

| Group member | Roll number |
|---|---|
| Shamraiz Shahbaz Cheema | F2023376245 |

## Problem

Food passes through many businesses, and each keeps its own records. When food is unsafe, it is slow to find where the problem started, and records can be changed to hide it. A shared chain of signed records gives everyone the same history.

## Objectives

- Record every step of a food product from farm to consumer.
- Make changes to old records detectable.
- Allow only registered businesses to write, each within its role.
- Warn consumers about recalled, expired or badly stored food.
- Show how hashing, signatures, mining and consensus work in a real use case.

## Features

- **Product history:** search by product id or scan the QR code.
- **Roles:** Food Authority, Farmer, Processor, Distributor, Retailer and Inspector.
- **Smart contract rules:** for example, only the current holder can ship a product, and it cannot be sold before it passes an inspection.
- **Temperature checks:** readings above the product's limit are flagged.
- **Inspection and recall:** a failed product is blocked, and a recall is shown to consumers.
- **Block explorer:** view every block, hash, transaction and signature.
- **Tampering test:** change a copy of the chain and see which blocks fail.
- **Several nodes:** a node can copy the longest valid chain from its peers.

## Technologies used

| Part | Technology |
|---|---|
| Language | Python 3.10 or newer |
| Blockchain | Written from scratch in Python (SHA-256, Merkle tree, Proof of Work) |
| Signatures | ECDSA on secp256k1, using the `cryptography` library |
| Smart contract | Python rules that every node runs on every transaction |
| Website | Flask, HTML and CSS |
| Storage | JSON files |
| Tests | pytest |

## Installation

1. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/). On Windows, tick **Add Python to PATH**.
2. Download this project and open a terminal in its folder.
3. Install the dependencies listed in `requirements.txt` (Flask, cryptography and pytest):

```
pip install -r requirements.txt
```

## Run the project

```
python app.py
```

Open <http://127.0.0.1:5000>. The first start takes a few seconds because it mines 12 demo blocks. To start again with fresh data, stop the app and delete the `data` folder.

### Demo accounts

The password for every account is `demo1234`.

| Username | Role | Can do |
|---|---|---|
| `authority` | Food Authority | Register participants, recall |
| `farmer` | Farmer | Register products, ship, recall own products |
| `processor` | Processor | Receive, process, ship |
| `distributor` | Distributor | Receive, ship |
| `retailer` | Retailer | Receive, sell |
| `inspector` | Inspector | Inspect, recall |

Whoever holds a product can also log its temperature.

### Try it

1. Log in as `farmer`, register a product and ship it to ColdLine Logistics.
2. Click **Mine block**.
3. Log in as `distributor` to receive it, then ship it to City Mart.
4. Log in as `inspector` and pass it.
5. Log in as `retailer`, receive it and sell it. Mine a block again.
6. Open the product page to see its journey.
7. Open **Verify** and click **Test: edit and mine again**.

### Run a second node

Keep the first node running and use a second terminal:

```
python app.py --port 5001 --data data2 --peers http://127.0.0.1:5000
```

Mine a block on the first node, then click **Sync with peers** on the **Blocks** page of the second. Accounts are not shared between nodes, so the second node is for reading and checking the chain.

### Scan the QR code with a phone

Run `python app.py --host 0.0.0.0`, then open `http://YOUR-COMPUTER-IP:5000` on the computer. The QR code will now work on a phone on the same Wi-Fi.

### Run the tests

```
python -m pytest
```

## How it works

1. A participant fills in a form. Their private key signs the transaction.
2. The contract checks the signature, the role and the state of the product. Invalid transactions are rejected.
3. Valid transactions wait until someone mines a block. Mining looks for a nonce that makes the block hash start with four zeros.
4. Each block stores the hash of the previous block and a Merkle root of its transactions.
5. If an old record is edited, its signature and the Merkle root no longer match. If the block is mined again, the signature is still wrong and the link from the next block breaks.

Product states: `In custody` → `In transit` → `In custody` → `Sold`. A failed inspection gives `Quarantined`, and a recall gives `Recalled`.

## Project structure

```
app.py                  Website, API and command line options
seed.py                 Demo participants and products
blockchain/crypto.py    Hashing, key pairs and signatures
blockchain/block.py     Transactions, Merkle tree, blocks and mining
blockchain/chain.py     Validation, storage and longest chain rule
blockchain/contract.py  Smart contract rules
blockchain/wallets.py   Password-protected private keys
blockchain/qr.py        QR code generator
templates/, static/     Web pages and styling
tests/                  Automated tests
screenshots/            Screenshots of the working project
```

## Screenshots

### Home
![Home](screenshots/01-home.png)

### Recalled product
![Recalled product](screenshots/03-recalled.png)

### Login
![Login](screenshots/04-login.png)

### Farmer registers a product
![Register product](screenshots/05-register-product.png)

### Transaction waiting to be mined
![Pending transaction](screenshots/06-pending.png)

### Block explorer
![Blocks](screenshots/07-blocks.png)

### Valid chain
![Valid chain](screenshots/08-verify-valid.png)

### Tampering detected
![Tampering detected](screenshots/09-tampering-detected.png)

### Participants
![Participants](screenshots/10-participants.png)

### On a phone
![Phone view](screenshots/11-mobile.png)

### Full product journey
![Product journey](screenshots/02-trace.png)

## Limitations

- This is a learning project on its own small blockchain, not on a public network such as Ethereum.
- The blockchain proves who recorded something and that it was not changed. It cannot prove that the person entered the truth.
- Private keys are kept, encrypted, on the server. A real system would keep them on each user's device.
- Temperatures are typed in by hand. Sensors could send them in future.
