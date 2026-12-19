use std::time::Duration;

fn valid_pack(id: &str) -> bool {
    matches!(id, "en" | "es" | "ru")
        || (cfg!(all(target_os = "macos", target_arch = "aarch64")) && id == "caramel-2")
}

fn management_route(action: &str, job_id: Option<&str>) -> Result<(&'static str, String), String> {
    let id = match job_id {
        Some(id)
            if !id.is_empty() && id.len() <= 64 && id.bytes().all(|b| b.is_ascii_hexdigit()) =>
        {
            id
        }
        None => "",
        _ => return Err("Invalid job ID".into()),
    };
    match (action, id.is_empty()) {
        ("catalog", true) => Ok(("GET", "/models".into())),
        ("download", true) => Ok(("POST", "/models/downloads".into())),
        ("remove", true) => Ok(("POST", "/models/removals".into())),
        ("migration", true) => Ok(("GET", "/models/migration".into())),
        ("migrate", true) => Ok(("POST", "/models/migration".into())),
        ("job", false) => Ok(("GET", format!("/models/downloads/{id}"))),
        ("cancel", false) => Ok(("POST", format!("/models/downloads/{id}/cancel"))),
        _ => Err("Invalid model management action".into()),
    }
}

pub(super) async fn manage_models(
    port: u16,
    token: &str,
    action: &str,
    job_id: Option<&str>,
    languages: Option<Vec<String>>,
    candidates: Option<Vec<String>>,
) -> Result<serde_json::Value, String> {
    let (method, route) = management_route(action, job_id)?;
    let client = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(15))
        .build()
        .map_err(|e| e.to_string())?;
    let url = format!("http://127.0.0.1:{port}{route}");
    let request = if method == "GET" {
        client.get(url)
    } else {
        client.post(url)
    };
    let request = request.header("X-Local-Voice-Management", token.trim());
    let request = if matches!(action, "download" | "remove") {
        let ids = languages.ok_or("Languages required")?;
        if ids.is_empty() || ids.iter().any(|id| !valid_pack(id)) {
            return Err("Invalid language selection".into());
        }
        request.json(&serde_json::json!({"languages": ids}))
    } else if action == "migrate" {
        let ids = candidates.ok_or("Migration candidates required")?;
        if ids.is_empty()
            || ids
                .iter()
                .any(|id| id.len() != 24 || !id.bytes().all(|b| b.is_ascii_hexdigit()))
        {
            return Err("Invalid migration candidate selection".into());
        }
        request.json(&serde_json::json!({"candidates": ids}))
    } else {
        request
    };
    let response = request
        .send()
        .await
        .map_err(|e| format!("Local service unavailable: {e}"))?;
    let status = response.status();
    let body: serde_json::Value = response
        .json()
        .await
        .map_err(|e| format!("Invalid service response: {e}"))?;
    if !status.is_success() {
        return Err(format!("Model management failed ({status}): {body}"));
    }
    Ok(body)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn model_ids_are_bounded() {
        assert!(valid_pack("en"));
        assert_eq!(
            valid_pack("caramel-2"),
            cfg!(all(target_os = "macos", target_arch = "aarch64"))
        );
        assert!(!valid_pack("../caramel-2"));
    }

    #[test]
    fn management_routes_are_bounded() {
        let cases = [
            ("catalog", None, "GET", "/models"),
            ("download", None, "POST", "/models/downloads"),
            ("remove", None, "POST", "/models/removals"),
            ("migration", None, "GET", "/models/migration"),
            ("migrate", None, "POST", "/models/migration"),
            ("job", Some("abc123"), "GET", "/models/downloads/abc123"),
            (
                "cancel",
                Some("abc123"),
                "POST",
                "/models/downloads/abc123/cancel",
            ),
        ];
        for (action, id, method, path) in cases {
            assert_eq!(management_route(action, id).unwrap(), (method, path.into()));
        }
        assert!(management_route("job", Some("../health")).is_err());
        assert!(management_route("download", Some("abc")).is_err());
    }
}
