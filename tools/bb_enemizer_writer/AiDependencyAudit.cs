using System.Text.Json;
using System.Text.RegularExpressions;
using BBFormats;

// Static observations only. aiThinkId is a parameter reference, not evidence
// that the engine uses this default instead of the placement ThinkParamID.
internal static class AiDependencyAudit
{
    internal sealed record Candidate(string Archive, string File, string Sha256, bool Registered);
    sealed record Actor(string Role, string Key, string Map, string Part,
        int NpcId, int? SourceNpcId, int PlacementThinkId);
    sealed record Goal(string Field, int Id, bool Logic);
    sealed record GoalField(string Field, List<int> DistinctIds, int RowsWithField);
    static readonly string[] GoalFields = ["logicId", "battleGoalID", "goalID_ToCaution", "goalID_ToFind", "goalID_ToInterest"];
    static string Leaf(string name) => name.Replace('\\', '/').Split('/')[^1];
    static string BareMap(string map) => map.Split('.')[0];

    internal static object Build(JsonElement plan, Bnd4 game, List<Paramdef> definitions,
        Func<string, int, bool, bool, bool> available,
        Func<int, bool, List<Candidate>> candidates)
    {
        Param? Read(string name) {
            var files = game.Files.Where(f => Leaf(f.Name) == name + ".param").ToList();
            if (files.Count != 1) return null;
            var param = Param.Read(files[0].Data);
            var defs = definitions.Where(d => d.ParamType == param.ParamType).ToList();
            if (defs.Count != 1) return null;
            param.Bind(defs[0]);
            return param;
        }
        // A field this row's definition lacks reads as no value, as before.
        static IEnumerable<object> Cells(IEnumerable<ParamRow> rows, string field) =>
            rows.Where(r => r.Has(field)).Select(r => r[field]);
        var npc = Read("NpcParam");
        var think = Read("NpcThinkParam");
        var actors = new List<Actor>();
        foreach (var swap in plan.GetProperty("swaps").EnumerateArray()) {
            var target = swap.GetProperty("target");
            int? source = swap.TryGetProperty("unscaled_target", out var unscaled)
                ? unscaled.GetProperty("npc_param_id").GetInt32() : null;
            foreach (var key in swap.GetProperty("destination_keys").EnumerateArray()) {
                string destination = key.GetString()!;
                int split = destination.IndexOf(':');
                actors.Add(new("primary", swap.GetProperty("logical_key").GetString()!,
                    BareMap(destination[..split]), destination[(split + 1)..],
                    target.GetProperty("npc_param_id").GetInt32(), source,
                    target.GetProperty("think_param_id").GetInt32()));
            }
        }
        if (plan.TryGetProperty("boss_actor_additions", out var additions))
            foreach (var addition in additions.EnumerateArray()) {
                var source = addition.GetProperty("source_archetype");
                string map = BareMap(addition.GetProperty("destination_map").GetString()!);
                string part = addition.GetProperty("destination_part").GetString()!;
                actors.Add(new("helper", map + ":" + part, map, part,
                    source.GetProperty("npc_param_id").GetInt32(), null,
                    source.GetProperty("think_param_id").GetInt32()));
            }

        object Inspect(Actor actor) {
            var rows = npc?.Rows.Where(r => r.Id == actor.NpcId).ToList() ?? [];
            int lookupId = actor.NpcId;
            string basis = actor.Role == "helper" ? "source_archetype" : "target";
            // The scaling stage passes the original input binder to AI. Report
            // source-only evidence honestly; this cannot verify the clone's value.
            if (rows.Count == 0 && actor.SourceNpcId is int sourceId) {
                lookupId = sourceId;
                basis = "unscaled_target_effective_row_not_in_input";
                rows = npc?.Rows.Where(r => r.Id == sourceId).ToList() ?? [];
            }
            var cells = Cells(rows, "aiThinkId").ToList();
            var ids = cells.Select(c => Convert.ToInt32(c)).Distinct().Order().ToList();
            string status = npc == null ? "npc_param_unavailable" : rows.Count == 0 ? "npc_row_missing"
                : cells.Count != rows.Count ? "ai_think_field_missing"
                : ids.Count != 1 ? "ambiguous_ai_think_id" : ids[0] <= 0 ? "nonpositive_default" : "resolved";
            int? defaultId = ids.Count == 1 ? ids[0] : null;
            var goals = new List<Goal>();
            var goalFields = new List<GoalField>();
            if (status == "resolved") {
                var defaults = think?.Rows.Where(r => r.Id == defaultId).ToList() ?? [];
                status = defaults.Count == 0 ? "default_think_row_missing" : "resolved";
                foreach (string field in GoalFields) {
                    var values = Cells(defaults, field).ToList();
                    var distinct = values.Select(c => Convert.ToInt32(c)).Distinct().ToList();
                    goalFields.Add(new(field, distinct.Order().ToList(), values.Count));
                    if (defaults.Count > 0 && (values.Count != defaults.Count || distinct.Count != 1)) {
                        status = "ambiguous_default_goal_fields";
                        goals.Clear();
                        continue;
                    }
                    if (status == "resolved" && distinct.Count == 1 && distinct[0] > 0) goals.Add(new(field, distinct[0], field == "logicId"));
                }
                if (status == "resolved" && goals.Count == 0) status = "default_has_no_positive_goals";
            }
            bool validMap = Regex.IsMatch(actor.Map, @"^m\d{2}_\d{2}_\d{2}_\d{2}$");
            return new {
                actor.Role, logical_key = actor.Key, destination_map = actor.Map, destination_part = actor.Part,
                destination_binder = validMap ? actor.Map[..^2] + "00.luabnd.dcx" : null,
                npc_param_id = actor.NpcId, lookup_npc_param_id = lookupId, lookup_basis = basis,
                placement_think_param_id = actor.PlacementThinkId, default_think_param_id = defaultId,
                distinct_default_ids = ids, default_goal_fields = goalFields, status,
                differs_from_placement = defaultId is int id ? (bool?)(id != actor.PlacementThinkId) : null,
                goals = goals.Select(g => new {
                    g.Field, g.Id, g.Logic,
                    available_before = validMap && available(actor.Map, g.Id, g.Logic, false),
                    available_after = validMap && available(actor.Map, g.Id, g.Logic, true),
                    authored_candidates = candidates(g.Id, g.Logic),
                }),
            };
        }
        return new {
            format = "bb-enemizer-ai-dependency-audit-v1", evidence = "inferred", defaults_imported = false,
            runtime_default_selection_verified = false, lua_execution_order_verified = false,
            npc_param_present = npc != null,
            actors = actors.OrderBy(a => a.Map, StringComparer.Ordinal).ThenBy(a => a.Part, StringComparer.Ordinal)
                .ThenBy(a => a.Role, StringComparer.Ordinal).Select(Inspect).ToList(),
        };
    }
}
