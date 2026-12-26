"""Replay static source, clock and contract predicates for each actual changed occurrence."""
from collections import Counter, defaultdict
import csv
from itertools import product
import json
from pathlib import Path

from v1_prepare import CACHE


def in_window(month, spec):
    return spec["start"] <= month < spec["end"]


def eligible(row, hashes, clock):
    return row[0] in hashes and in_window(row[2],clock)


def match_months(rows, hashes, clock, config):
    return sorted({r[2] for r in rows if eligible(r,hashes,clock) and r[3] in config["procedure_codes"]})


def put(stream, value):
    stream.write(json.dumps(value,separators=(",",":"))+"\n")


def explain(db, folder, previous, current):
    old = previous or dict(current, loaded=[])
    old_files = {p["sha256"] for p in old["loaded"]}
    new_files = {p["sha256"] for p in current["loaded"]}
    names = {p["sha256"]:Path(p["file"]).stem+"-"+p["sha256"][:12]
             for p in [*old["loaded"],*current["loaded"]]}
    def locator(row):
        return names[row[0]] + f"-{row[1]:06}"
    db.read_parquet([str(CACHE/sha/"rows.parquet") for sha in sorted(names)]).create_view("evidence_source")
    db.execute("CREATE TEMP TABLE interested AS SELECT * FROM saved_tokens UNION SELECT * FROM prior_tokens")
    observations = defaultdict(list)
    positions = {}
    for token,sha,pos,prod,code,facility,processing in db.execute("""SELECT AP_CNSPCN,file_sha256,source_row,
        AP_CMP,AP_PRIPAL,AP_CODUNI,AP_MVM FROM evidence_source SEMI JOIN interested USING(AP_CNSPCN)
        WHERE active AND token_status='usable'""").fetchall():
        row = (sha,pos,prod,code,facility,processing)
        observations[token].append(row)
        positions[(sha,pos)] = token,row
    sides = []
    for table in ("prior_rows","saved_rows"):
        groups = defaultdict(list)
        for token,sha,pos in db.execute(f"SELECT AP_CNSPCN,file_sha256,source_row FROM {table}").fetchall():
            groups[token].append((sha,pos))
        sides.append(groups)
    before, after = sides
    changes = defaultdict(list)
    for tag,sha,pos,rank in db.execute("""SELECT direction,file_sha256,source_row,occurrence FROM read_parquet(?)
            ORDER BY direction,file_sha256,source_row""",[str(folder/"changes.parquet")]).fetchall():
        token,row = positions[sha,pos]
        changes[token].append((tag,row,rank))
    inventory, membership = Counter(), Counter()
    unresolved = 0
    clocks = [old,current]
    files = [old_files,new_files]
    configs = [old["config"],current["config"]]
    cfg_changed = configs[0] != configs[1]
    by_case = sorted((min(locator(r) for r in rows),token) for token,rows in observations.items())
    with (folder/"cases.jsonl").open("w",encoding="utf8") as cases, (folder/"ledger.jsonl").open("w",encoding="utf8") as ledger, (folder/"case_index.csv").open("w",newline="",encoding="utf8") as idx:
        writer = csv.writer(idx)
        writer.writerow(["case_id","membership","changed_occurrences","unresolved_occurrences","case_line"])
        for line,(case_id,token) in enumerate(by_case,1):
            rows = sorted(observations[token],key=locator)
            # Each digit selects old (0) or new (1) source inventory, clock, and config.
            controls = {}
            for f,c,k in product(range(2),repeat=3):
                months = match_months(rows,files[f],clocks[c],configs[k])
                controls[f"{f}{c}{k}"] = {"months":months,"selected":len(months)>=configs[k]["minimum_distinct_production_months"]}
            was,now = controls["000"],controls["111"]
            flips = [bits for bits,state in controls.items() if was["selected"] != now["selected"]
                     and state["selected"] == now["selected"]]
            sufficient = [[name for bit,name in zip(bits,("source","clock","config")) if bit=="1"] for bits in flips
                          if not any(other!=bits and all(a<=b for a,b in zip(other,bits)) for other in flips)]
            prior_match = [r for r in rows if eligible(r,old_files,old) and r[3] in configs[0]["procedure_codes"]]
            next_match = [r for r in rows if eligible(r,new_files,current) and r[3] in configs[1]["procedure_codes"]]
            expired = [locator(r) for r in prior_match if not in_window(r[2],current)]
            arrived = [locator(r) for r in next_match if r[0] not in old_files]
            prior_ids = sorted(r[:2] for r in rows if was["selected"] and eligible(r,old_files,old))
            next_ids = sorted(r[:2] for r in rows if now["selected"] and eligible(r,new_files,current))
            assert prior_ids == sorted(before[token]) and next_ids == sorted(after[token])
            status = "entered" if not was["selected"] else "exited" if not now["selected"] else "retained"
            membership[status] += 1
            case_unresolved = 0
            # Compute observed changes at the downstream grain for this token.
            net = Counter()
            old_groups,new_groups = set(),set()
            for keys,sign,groups in ((prior_ids,-1,old_groups),(next_ids,1,new_groups)):
                for key in keys:
                    row = positions[key][1]
                    group = row[4],row[2]
                    net[group] += sign
                    groups.add(group)
            effect = [[*g,net[g],int(g in new_groups)-int(g in old_groups)]
                      for g in sorted(net) if net[g] or (g in new_groups)!=(g in old_groups)]
            for direction,row,rank in changes[token]:
                expected_side = (row[:2] in next_ids, row[:2] in prior_ids)
                labels = []
                if expected_side != ((True,False) if direction=="added" else (False,True)):
                    labels.append("unresolved_occurrence_witness")
                    case_unresolved += 1
                else:
                    if row[0] in new_files-old_files:
                        labels.append("source_observation_added")
                    if row[0] in old_files-new_files:
                        labels.append("source_observation_withdrawn")
                    if direction=="added" and not in_window(row[2],old):
                        labels.append("history_month_entered")
                    if direction=="removed" and not in_window(row[2],current):
                        labels.append("history_month_expired")
                    if status in ("entered","exited"):
                        labels.append("threshold_entry" if status=="entered" else "threshold_exit")
                        if arrived:
                            labels.append("new_matching_observation")
                        if expired:
                            labels.append("qualifying_month_expired")
                        if direction=="added" and eligible(row,old_files,old):
                            labels.append("historical_scope_expansion")
                        if direction=="removed" and eligible(row,new_files,current):
                            labels.append("historical_scope_contraction")
                        # Compare the config toggle at fixed source and clock.
                        if cfg_changed and any(controls[f"{f}{c}0"]["selected"] != controls[f"{f}{c}1"]["selected"]
                                               for f,c in product(range(2),repeat=2)):
                            labels.append("declared_configuration_change")
                    if not labels:
                        labels.append("unresolved_change")
                        case_unresolved += 1
                inventory.update(labels)
                computation = [v for v in labels if v in ("threshold_entry","threshold_exit")]
                propagation = [v for v in labels if v.startswith("historical_scope_")]
                put(ledger,{"case_id":case_id,"direction":direction,"row":locator(row),"occurrence":rank,
                            "labels":labels,"trigger_or_evidence":[v for v in labels if v not in computation+propagation],
                            "qualification_change":computation,"history_propagation":propagation,
                            "facility":row[4],"production":row[2]})
            put(cases,{"case_id":case_id,"token_hex":token.hex(),"membership":status,"controls":controls,
                "minimal_sufficient_changes_to_membership":sufficient,
                "observations":[[locator(r),r[2],r[5],r[3],r[4]] for r in rows],
                "before_matches":[locator(r) for r in prior_match],"after_matches":[locator(r) for r in next_match],
                "expired_match_rows":expired,"arriving_match_rows":arrived,
                "before_history":sorted(locator(positions[k][1]) for k in prior_ids),
                "after_history":sorted(locator(positions[k][1]) for k in next_ids),
                "facility_month_effects":effect})
            writer.writerow([case_id,status,len(changes[token]),case_unresolved,line])
            unresolved += case_unresolved
    total = sum(map(len,changes.values()))
    assert total == current["counts"]["added"] + current["counts"]["removed"]
    assert membership["entered"]+membership["retained"] == current["counts"]["qualified_tokens"]
    return {"membership":dict(membership),"cases":len(by_case),"ledger_occurrences":total,
            "overlapping_label_counts":dict(sorted(inventory.items())),"unresolved_occurrences":unresolved}
