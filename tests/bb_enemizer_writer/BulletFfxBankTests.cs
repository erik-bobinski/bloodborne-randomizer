internal static class BulletFfxBankTests
{
    internal static void Run() {
        const string map = "m24_01_00_00";
        foreach (string file in new[] { "frpg_sfxbnd_m24.ffxbnd.dcx", "frpg_sfxbnd_m24_01.ffxbnd.dcx" })
            if (BulletFfxRequirements.Bank(map, file) != file) throw new Exception("matching bullet bank refused");
        foreach (string file in new[] { "frpg_sfxbnd_m24_02.ffxbnd.dcx", "frpg_sfxbnd_m23.ffxbnd.dcx" }) {
            bool refused = false;
            try { BulletFfxRequirements.Bank(map, file); }
            catch (InvalidDataException) { refused = true; }
            if (!refused) throw new Exception("unrelated bullet bank accepted");
        }
        Console.WriteLine("PASS: exact Bullet FFX area/subarea binding");
    }
}
