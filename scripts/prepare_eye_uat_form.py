"""Apply the UAT changes to an exported eye form resource without replacing its identity."""

import argparse
import copy
import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid5

FORM_UUID = "99da6f67-d667-4ef2-b598-a91090a867c4"
DISCHARGE = "Mucopurulent discharge"
COMPLAINTS = ("Red eye", "Eye discharge", "Routine eye check-up")
DR_GRADES = (
    "No diabetic retinopathy", "Mild nonproliferative diabetic retinopathy",
    "Moderate nonproliferative diabetic retinopathy",
    "Severe nonproliferative diabetic retinopathy", "Proliferative diabetic retinopathy",
)


def concept_uuid(name):
    return str(uuid5(UUID(FORM_UUID), name))


def answer(label):
    return {
        "uuid": concept_uuid(label),
        "displayString": label,
        "name": {"display": label, "name": label, "locale": "en"},
    }


def add_answer(control, item):
    entry = dict(item, translationKey=f"EYE_UAT_{item['uuid']}_{control['id']}")
    answers = control["concept"]["answers"]
    if entry["uuid"] not in {option["uuid"] for option in answers}:
        answers.append(entry)


def acuity_options(control, pinhole=False):
    answers = []
    seen_hm = False
    for item in control["concept"]["answers"]:
        if item["displayString"] == "HM":
            if seen_hm:
                continue
            seen_hm = True
        if not pinhole or item["displayString"] != "PH":
            answers.append(item)
    return answers


def change_resource(resource):
    if resource["uuid"] != FORM_UUID or resource["name"] != "Comprehensive Ophthalmic Examinations":
        raise ValueError("Unexpected eye examination identity")
    resource = copy.deepcopy(resource)
    sections = {c["id"]: c for c in resource["controls"]}
    controls = {c["id"]: c for section in sections.values() for c in section.get("controls", [])}

    def new_field(section_id, field_id, row, column, title, name=None, options=()):
        section = sections[section_id]
        location = {"column": column, "row": row}
        if any(c["id"] == field_id or c["properties"]["location"] == location for c in section["controls"]):
            raise ValueError(f"Existing control or position for {field_id}")
        key = f"EYE_UAT_FIELD_{field_id}"
        name = name or title
        control = {
            "type": "obsControl", "id": field_id,
            "label": {"id": field_id, "type": "label", "value": title, "translationKey": key, "units": ""},
            "properties": {
                "location": location, "mandatory": False, "notes": False, "addMore": False,
                "hideLabel": False, "controlEvent": False, "dropDown": bool(options),
            },
            "concept": {
                "uuid": concept_uuid(name), "name": name, "conceptClass": "Question",
                "datatype": "Coded" if options else "Text",
                "description": {"value": name, "translationKey": f"{key}_DESC"},
                "answers": [],
            },
        }
        for item in options:
            add_answer(control, item)
        section["controls"].append(control)

    for label in COMPLAINTS:
        add_answer(controls["159"], answer(label))
    for item in controls["159"]["concept"]["answers"]:
        if item["uuid"] == "cd8ba927-8752-4bfc-b6dd-ed5a86e8e3dd":
            item["displayString"] = "Difficulty reading"
            item["name"]["display"] = "Difficulty reading"
            item["translationKey"] = "EYE_UAT_DIFFICULTY_READING"

    new_field("17", "901", 8, 0, "Referred by", "Referred by, Eye exam")
    new_field("17", "902", 9, 0, "Reason for referral", "Reason for referral, Eye exam")
    new_field("21", "903", 15, 0, "Diabetes duration (include unit)")
    new_field("21", "904", 16, 0, "Diabetes medication")
    new_field("21", "905", 17, 0, "Random blood sugar (include unit)")

    for field_id in ("415", "416", "417", "419"):
        controls[field_id]["concept"]["answers"] = acuity_options(controls[field_id])

    normal = next(item for item in controls["465"]["concept"]["answers"] if item["displayString"] == "Normal")
    for column, side, pair in (
        (0, "Right eye", ("417", "443", "487", "473")),
        (1, "Left eye", ("419", "444", "488", "474")),
    ):
        va, conjunctiva, optic_disc, macula = pair
        new_field("263", str(906 + column), 2, column, "With pinhole", f"Pinhole visual acuity, {side}",
                  acuity_options(controls[va], pinhole=True))
        new_field("266", str(908 + column), 4, column, "Peripheral fundus findings", f"Peripheral fundus findings, {side}")
        new_field("266", str(910 + column), 5, column, "Diabetic retinopathy grade", f"Diabetic retinopathy grade, {side}",
                  [answer(grade) for grade in DR_GRADES])
        add_answer(controls[conjunctiva], answer(DISCHARGE))
        add_answer(controls[optic_disc], normal)
        add_answer(controls[macula], normal)
    return resource


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Raw resource JSON, e.g. from production v1 after recovery")
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--source-sha256", required=True, help="SHA-256 of the approved source resource")
    args = parser.parse_args()
    source = args.source.read_bytes()
    if hashlib.sha256(source).hexdigest() != args.source_sha256.lower():
        parser.error("Source resource does not match the approved SHA-256")
    result = change_resource(json.loads(source))
    with args.candidate.open("x") as output:
        json.dump(result, output, ensure_ascii=False, separators=(",", ":"))
        output.write("\n")


if __name__ == "__main__":
    main()
