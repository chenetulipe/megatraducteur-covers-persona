using System.ComponentModel.DataAnnotations;
using megatraducteur.covers.Template.Configuration;

namespace megatraducteur.covers.Configuration;

public enum CoverMode
{
    [Display(Name = "Désactivée")]
    Desactivee,

    [Display(Name = "Remplace l'originale")]
    Remplacer,

    [Display(Name = "Aléatoire avec l'originale")]
    Aleatoire,
}

/// <summary>
/// Une option par cover : les propriétés sont générées par le Covers Lab
/// dans Generated/CoversConfig.g.cs (à partir de covers.json).
/// </summary>
public partial class Config : Configurable<Config>
{
    public CoverMode GetMode(string key)
        => typeof(Config).GetProperty(key)?.GetValue(this) is CoverMode mode ? mode : CoverMode.Desactivee;
}

public class ConfiguratorMixin : ConfiguratorMixinBase
{
}
