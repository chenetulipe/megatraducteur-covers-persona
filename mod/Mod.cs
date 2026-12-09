using System.Text;
using System.Text.Json;
using BGME.Framework.Interfaces;
using CriFs.V2.Hook.Interfaces;
using Reloaded.Mod.Interfaces;
using Reloaded.Universal.Redirector.Interfaces;
using megatraducteur.covers.Template;
using megatraducteur.covers.Configuration;

namespace megatraducteur.covers;

public record Movie(string Bind, string File);

public record Redirect(string Stem, string Old, string File);

public record Cover(string Key, string Game, int CueId, int[] Targets, Movie[]? Movies, Redirect[]? Redirects);

/// <summary>
/// Les fichiers audio sont dans BGME/&lt;jeu&gt;/ : BGME Framework les charge comme nouvelles pistes (via Ryo).
/// Ce mod lit covers.json et envoie à BGME un script de musique selon la config :
/// chaque piste d'origine visée est remplacée par la cover, ou tirée au hasard avec l'originale.
/// </summary>
public class Mod : ModBase
{
    private readonly IModLoader _modLoader;
    private readonly ILogger _logger;
    private readonly IModConfig _modConfig;
    private Config _configuration;

    // Typé object : IBgmeApi vient de BGME Framework, absent si le joueur ne l'a pas activé.
    private object? _bgme;
    private readonly string? _game;
    private readonly string _modDir;
    private readonly Cover[] _covers = [];
    private Func<string>? _script;

    public Mod(ModContext context)
    {
        _modLoader = context.ModLoader;
        _logger = context.Logger;
        _configuration = context.Configuration;
        _modConfig = context.ModConfig;
        _modDir = _modLoader.GetDirectoryForModId(_modConfig.ModId);

        _game = DetectGame(_modLoader.GetAppConfig().AppId);
        if (_game == null)
        {
            Log($"Jeu non pris en charge ({_modLoader.GetAppConfig().AppId}).");
            return;
        }

        try
        {
            var json = File.ReadAllText(Path.Join(_modDir, "covers.json"));
            _covers = JsonSerializer.Deserialize<Cover[]>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true }) ?? [];
        }
        catch (Exception e)
        {
            Log($"covers.json illisible : {e.Message}");
            return;
        }

        if (_game is "P5T" or "P4AU")
        {
            BindRedirects();
            return;
        }

        if (_game != "P3R") BindMovies();

        if (!BindBgme())
            Log("BGME Framework introuvable : installe-le et active-le pour ce jeu (Reloaded-II, mods du jeu).");
    }

    // À part : BGME.Framework.Interfaces n'est chargé que si BGME est là (sinon le mod ne doit pas planter).
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private bool BindBgme()
    {
        try
        {
            _modLoader.GetController<IBgmeApi>().TryGetTarget(out var api);
            if (api == null) return false;
            _bgme = api;
        }
        catch (Exception e) when (e is FileNotFoundException or FileLoadException)
        {
            return false;
        }
        Apply();
        return true;
    }

    // À part : Universal Redirector sert à P5T (paires .acb/.awb) et P4AU (assets FPAC).
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private void BindRedirects()
    {
        _modLoader.GetController<IRedirectorController>().TryGetTarget(out var redirector);
        if (redirector == null)
        {
            Log($"Universal Redirector introuvable : installe-le et active-le pour {_game}.");
            return;
        }

        var gameDir = Path.GetDirectoryName(_modLoader.GetAppConfig().AppLocation) ?? AppContext.BaseDirectory;
        var covers = _covers
            .Where(c => c.Game == _game && c.Redirects is { Length: > 0 })
            .Select(c => (Cover: c, Mode: _configuration.GetMode(c.Key)))
            .Where(x => x.Mode != CoverMode.Desactivee)
            .ToList();

        foreach (var stem in covers.SelectMany(x => x.Cover.Redirects!.Select(r => r.Stem)).Distinct())
        {
            var forStem = covers.Where(x => x.Cover.Redirects!.Any(r => r.Stem == stem)).ToList();
            var pool = forStem.Select(x => (Cover?)x.Cover).ToList();
            if (forStem.Any(x => x.Mode == CoverMode.Aleatoire)) pool.Add(null);

            var chosen = pool[Random.Shared.Next(pool.Count)];
            if (chosen == null)
            {
                Log($"{_game} {stem} -> originale (aléatoire)");
                continue;
            }
            foreach (var r in chosen.Redirects!.Where(r => r.Stem == stem))
            {
                var modPath = Path.Join(_modDir, r.File);
                if (File.Exists(modPath)) redirector.AddRedirect(Path.Join(gameDir, r.Old), modPath);
            }
            Log($"{_game} {stem} -> {chosen.Key}");
        }
    }

    /// <summary>
    /// Openings : la vidéo refaite (bande-son = cover) remplace celle du jeu via CriFs.
    /// Pris en compte au lancement : « Aléatoire » tire au sort une fois par lancement.
    /// </summary>
    private void BindMovies()
    {
        var chosen = new List<Movie>();
        foreach (var cover in _covers.Where(c => c.Game == _game && c.Movies is { Length: > 0 }))
        {
            var mode = _configuration.GetMode(cover.Key);
            if (mode == CoverMode.Desactivee) continue;
            if (mode == CoverMode.Aleatoire && Random.Shared.Next(2) == 0)
            {
                Log($"{cover.Key} : vidéo d'origine pour ce lancement (aléatoire).");
                continue;
            }
            foreach (var movie in cover.Movies!)
            {
                var file = Path.Join(_modDir, movie.File);
                if (File.Exists(file)) chosen.Add(movie with { File = file });
                else Log($"{cover.Key} : vidéo absente ({movie.File}).");
            }
        }
        if (chosen.Count > 0) BindWithCriFs(chosen);
    }

    // À part : CriFs n'est chargé que dans les jeux CRI (pas P3R), ce code ne doit pas être compilé ailleurs.
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private void BindWithCriFs(List<Movie> chosen)
    {
        _modLoader.GetController<ICriFsRedirectorApi>().TryGetTarget(out var criFs);
        if (criFs == null)
        {
            Log("CriFs introuvable : les openings ne seront pas remplacés (active BGME Framework pour ce jeu).");
            return;
        }

        criFs.AddBindCallback(context =>
        {
            foreach (var movie in chosen)
            {
                context.RelativePathToFileMap[movie.Bind] = new()
                {
                    new()
                    {
                        FullPath = movie.File,
                        LastWriteTime = File.GetLastWriteTimeUtc(movie.File),
                        ModId = _modConfig.ModId,
                    },
                };
                Log($"Opening remplacé : {movie.Bind}");
            }
        });
    }

    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private void Apply()
    {
        if (_bgme is not IBgmeApi bgme || _game == null) return;

        var text = BuildScript(_game);
        Func<string> script = () => text;

        if (_script == null) bgme.AddMusicScript(script);
        else bgme.AddMusicScript(script, _script); // remplace l'ancien script (config changée en jeu)
        _script = script;
    }

    private string BuildScript(string game)
    {
        var audioDir = Path.Join(_modDir, "BGME", game);
        var sb = new StringBuilder($"// MegaTraducteur FR - {game}\n");

        var active = _covers
            .Where(c => c.Game == game && c.Targets.Length > 0)
            .Select(c => (Cover: c, Mode: _configuration.GetMode(c.Key)))
            .Where(x => x.Mode != CoverMode.Desactivee)
            .Where(x =>
            {
                var hasFile = Directory.Exists(audioDir) && Directory.EnumerateFiles(audioDir, $"{x.Cover.CueId}_*").Any();
                if (!hasFile) Log($"{x.Cover.Key} : fichier audio absent, ignorée.");
                return hasFile;
            })
            .ToList();

        foreach (var target in active.SelectMany(x => x.Cover.Targets).Distinct())
        {
            var forTarget = active.Where(x => x.Cover.Targets.Contains(target)).ToList();
            var pool = forTarget.Select(x => x.Cover.CueId).ToList();
            if (forTarget.Any(x => x.Mode == CoverMode.Aleatoire)) pool.Insert(0, target);

            var music = pool.Count == 1 ? pool[0].ToString() : $"random_song([{string.Join(", ", pool)}])";
            sb.Append($"global_bgm[{target}]:\n  music = {music}\nend\n\n");
            Log($"Piste {target} -> {music}");
        }

        return sb.ToString();
    }

    private static string? DetectGame(string appId)
    {
        appId = appId.ToLowerInvariant();
        if (appId.Contains("p5r")) return "P5R";
        if (appId.Contains("p4g")) return "P4G";
        if (appId.Contains("p3r")) return "P3R";
        if (appId.Contains("p3p")) return "P3P";
        if (appId.Contains("persona 5 tactica") || appId.Contains("p5t")) return "P5T";
        if (appId.Contains("p4u2") || appId.Contains("persona 4 arena")) return "P4AU";
        return null;
    }

    private void Log(string message) => _logger.WriteLine($"[{_modConfig.ModId}] {message}");

    #region Standard Overrides
    public override void ConfigurationUpdated(Config configuration)
    {
        _configuration = configuration;
        Log("Config modifiée : mise à jour des musiques.");
        if (_bgme != null) Apply();
    }
    #endregion

    #region For Exports, Serialization etc.
#pragma warning disable CS8618
    public Mod() { }
#pragma warning restore CS8618
    #endregion
}
