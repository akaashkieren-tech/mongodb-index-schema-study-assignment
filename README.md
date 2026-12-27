# MongoDB index and schema design experiments (SEG2102)
1. Install MongoDB 8.0 and Python 3.12.
2. `pip install pymongo matplotlib`
3. `MONGOD=/path/to/mongod python experiments.py` (writes results.json; about 2 minutes on 1 vCPU)
4. `python make_figures.py`

Data are synthetic and generated from fixed seeds. Timings vary between machines and runs.
`experiments.py` deletes ./dbdata at start and uses port 27099. Passwords in the script are for the local lab only.
