// Builds pokeldn/swsh/data/nest_ranks.json: [species, form, Gigantamax, rank mask] for every boss a
// base Max Raid den holds, bit r set when a den gives it at star rank r (0 to 4), both versions
// together as services/pkhex RaidBoss reads them (a rank's levels are 15 + 10 rank to 20 + 10 rank).
//     DOTNET_ROLL_FORWARD=Major dotnet run --project scripts/swsh_nest_ranks | python3 -c \
//         "import json,sys; print(json.dumps({'ranks': json.load(sys.stdin)}, separators=(',', ':')))" \
//         > pokeldn/swsh/data/nest_ranks.json
using System; using System.Linq; using System.Reflection; using PKHeX.Core;
EncounterStatic8N[] Nest(string n) => (EncounterStatic8N[])typeof(EncounterStatic8N).Assembly.GetType("PKHeX.Core.Encounters8Nest")!.GetField(n, BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Static)!.GetValue(null)!;
var ranks = Nest("Nest_SW").Concat(Nest("Nest_SH"))
    .GroupBy(e => (S: (int)e.Species, F: (int)e.Form, G: e.CanGigantamax))
    .OrderBy(g => g.Key.S).ThenBy(g => g.Key.F).ThenBy(g => g.Key.G)
    .Select(g => {
        int mask = 0;
        foreach (var e in g) for (int r = (e.LevelMin - 15) / 10; r <= (e.LevelMax - 20) / 10; r++) mask |= 1 << r;
        return $"[{g.Key.S},{g.Key.F},{(g.Key.G ? 1 : 0)},{mask}]";
    });
Console.WriteLine("[" + string.Join(",", ranks) + "]");
