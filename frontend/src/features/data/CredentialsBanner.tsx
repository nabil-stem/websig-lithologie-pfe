import type { CredentialsStatus } from "../../api/client";

/** 4. Earthdata credentials live on the server only: no password field, ever. */
export function CredentialsBanner({ status, error }: { status: CredentialsStatus | null; error: string | null }) {
  if (error && !__DEV_INFO__) return <p className="muted small" role="status">Disponibilité du téléchargement EMIT inconnue.</p>;
  if (error) return <p className="muted small" role="status">État des identifiants Earthdata inconnu : {error}</p>;
  if (!status) return null;
  if (!__DEV_INFO__) {
    return status.earthdata === "missing" ? (
      <p className="data-warning" role="note">Téléchargement EMIT indisponible. La recherche EMIT et l’acquisition Sentinel-2 restent disponibles.</p>
    ) : null;
  }
  if (status.earthdata === "missing") {
    return (
      <div className="data-warning" role="note" aria-label="Identifiants NASA Earthdata">
        <p><strong>Téléchargement EMIT indisponible : identifiants NASA Earthdata absents du serveur.</strong></p>
        <p>
          Les granules EMIT exigent un jeton NASA Earthdata configuré <strong>sur le serveur</strong> par
          l'administrateur : variable <code>WEBSIG_EARTHDATA_TOKEN</code> dans le fichier <code>.env</code>
          (voir <code>docs/EXPLOITATION.md</code>), puis redémarrage de l'API et du worker.
        </p>
        <p>
          La recherche EMIT reste possible, et Sentinel-2 se télécharge sans identifiant. Aucun mot de passe
          n'est demandé dans cette interface.
        </p>
      </div>
    );
  }
  return (
    <p className="muted small" role="status">
      Identifiants NASA Earthdata configurés sur le serveur ({status.earthdata === "token" ? "jeton" : "fichier .netrc"}) :
      téléchargement EMIT possible.
    </p>
  );
}
