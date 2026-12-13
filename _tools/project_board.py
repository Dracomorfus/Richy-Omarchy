"""Map Richy activity to a linked, private GitHub Project."""
import re

import connections
import worker_github

PROJECT = """
query($owner:String!,$name:String!){
 repository(owner:$owner,name:$name){
  nameWithOwner isPrivate hasIssuesEnabled
  projectsV2(first:100){ nodes{
   id number public closed viewerCanUpdate url
   field(name:"Status"){... on ProjectV2SingleSelectField { id options{id name} }}
  }}
 }
}"""
ITEM = """
query($owner:String!,$name:String!,$number:Int!){
 repository(owner:$owner,name:$name){
  nameWithOwner
  issue(number:$number){
   id number state
   projectItems(first:100,includeArchived:true){
    pageInfo{hasNextPage}
    nodes{id isArchived project{id} fieldValueByName(name:"Status"){
     ... on ProjectV2ItemFieldSingleSelectValue{name}
    }}
   }
  }
 }
}"""
ADD = """
mutation($project:ID!,$issue:ID!){
 addProjectV2ItemById(input:{projectId:$project,contentId:$issue}){item{id}}
}"""
SET = """
mutation($project:ID!,$item:ID!,$field:ID!,$option:String!){
 updateProjectV2ItemFieldValue(input:{
  projectId:$project,itemId:$item,fieldId:$field,value:{singleSelectOptionId:$option}
 }){projectV2Item{id}}
}"""


def graphql(query, **variables):
    result = worker_github.api("graphql", method="POST", body={"query": query, "variables": variables})
    if not isinstance(result, dict) or result.get("errors") or not isinstance(result.get("data"), dict):
        raise ValueError("GitHub Projects did not return a complete result. Check project access.")
    return result["data"]


def status_for(jobs):
    """A review or interruption retains work. An abandoned claim cannot prove completion."""
    if not jobs:
        return None
    if any(j["state"] in {"running", "interrupted", "review"} for j in jobs):
        return "In Progress"
    if all(j["state"] == "integrated" and re.fullmatch(r"[0-9a-f]{40,64}", j.get("result") or "")
           for j in jobs):
        return "Done"
    return "Todo"


def inspect(root, settings):
    repo = settings["repository"]
    if settings["tracker"] != "github" or connections.github_origin(root) != repo:
        raise ValueError("Review the GitHub repository in ./richy setup.")
    owner, name = repo.split("/")
    response = graphql(PROJECT, owner=owner, name=name)["repository"]
    if (not response or response["nameWithOwner"].lower() != repo.lower()
            or response["isPrivate"] is not True or response["hasIssuesEnabled"] is not True):
        raise ValueError("Choose a private GitHub repository with Issues enabled.")
    number = settings["project"]
    urls = {f"https://github.com/{kind}/{owner}/projects/{number}".lower() for kind in ("users", "orgs")}
    matches = [b for b in response["projectsV2"]["nodes"] if b and b["url"].lower() in urls
               and b["number"] == number and b["public"] is False and b["closed"] is False
               and b["viewerCanUpdate"] is True]
    if len(matches) != 1:
        raise ValueError("Link a writable private project owned by the repository owner.")
    board = matches[0]
    field = board["field"]
    options = {o["name"]: o["id"] for o in field["options"]} if field else {}
    if not all(options.get(k) for k in ("Todo", "In Progress", "Done")):
        raise ValueError("Project Status needs Todo, In Progress and Done.")
    return {"id": board["id"], "field": field["id"], "options": options, "url": board["url"]}


def lookup(settings, number, project):
    owner, name = settings["repository"].split("/")
    repo = graphql(ITEM, owner=owner, name=name, number=number)["repository"]
    if not repo or repo["nameWithOwner"].lower() != settings["repository"].lower():
        raise ValueError("GitHub repository changed.")
    issue = repo["issue"]
    if not issue or issue["number"] != number:
        raise ValueError("Missing GitHub issue.")
    items = issue["projectItems"]
    linked = [i for i in items["nodes"] if i and (i.get("project") or {}).get("id") == project]
    if items["pageInfo"]["hasNextPage"] or len(linked) > 1 or (linked and linked[0]["isArchived"]):
        raise ValueError("Review the issue's archived or ambiguous project membership.")
    return issue, linked[0] if linked else None


def sync(root, settings, issue, status=None):
    """Add if absent. A regression report alone must never move existing work backwards."""
    if "project" not in settings:
        return None
    connections.validate_issue(root, issue, settings)
    if settings != connections.read(root):
        raise ValueError("Settings changed before updating the project.")
    board = inspect(root, settings)
    project = board["id"]
    number = int(issue[3:])
    ticket, item = lookup(settings, number, project)
    if ticket["state"] == "CLOSED" and status is None:
        return {"url": board["url"], "skipped": "closed issue"}
    if ticket["state"] != "OPEN" and status != "Done":
        raise ValueError("Review the closed issue before moving it.")
    if not item:
        added = graphql(ADD, project=project, issue=ticket["id"])
        expected = added["addProjectV2ItemById"]["item"]["id"]
        ticket, item = lookup(settings, number, project)
        if not item or item["id"] != expected:
            raise ValueError("GitHub did not confirm project membership.")
    current = (item["fieldValueByName"] or {}).get("name")
    desired = status or current or "Todo"
    if desired != current:
        if current and current not in ("Todo", "In Progress", "Done"):
            raise ValueError("Review the custom project status before moving it.")
        if ticket["state"] != "OPEN" and desired != "Done":
            raise ValueError("The issue was closed during the update.")
        changed = graphql(SET, project=project, item=item["id"],
                          field=board["field"], option=board["options"][desired])
        if changed["updateProjectV2ItemFieldValue"]["projectV2Item"]["id"] != item["id"]:
            raise ValueError("Unexpected project item.")
        _, saved = lookup(settings, number, project)
        if not saved or (saved["fieldValueByName"] or {}).get("name") != desired:
            raise ValueError("GitHub did not confirm the new status.")
    return {"url": board["url"], "status": desired}
