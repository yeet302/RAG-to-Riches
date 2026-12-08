import asyncio
from dataclasses import replace

import httpx
import pytest

from docs_agent.config import Settings
from docs_agent.discovery import official_url, parse_page
from docs_agent.main import DocsAgent

ROOT = 'https://opentelemetry.io/docs/demo/'


def agent(handler, **changes):
    settings = replace(Settings(paths=()), **changes)
    return DocsAgent(settings, docs_transport=httpx.MockTransport(handler))


def test_dynamic_discovery_both_sources():
    visited = []
    def handler(request):
        url = str(request.url)
        visited.append(url)
        if '/git/trees/' in url:
            return httpx.Response(200, json={'tree': [
                {'path': 'src/ad/docs/new-runbook.md', 'type': 'blob'},
                {'path': 'src/ad/Main.java', 'type': 'blob'},
                {'path': 'src/checkout/README.md', 'type': 'blob'}]})
        if '/contents/src/ad/docs/new-runbook.md' in url:
            return httpx.Response(200, text='Ad troubleshooting: inspect feature flags.')
        if url == ROOT:
            return httpx.Response(200, text='<nav>Navigation boilerplate</nav><main><h1>Demo</h1>'
                '<a href="services/ad/">Ad</a><a href="https://evil.example/">Other</a>'
                '<a href="/docs/collector/">Collector</a></main>')
        if url == ROOT + 'services/ad/':
            return httpx.Response(200, text='<div class="td-content"><h2 id="flags">Feature flags</h2>'
                '<p>Ad troubleshooting uses feature flags.</p><a href="../../">Back</a>'
                '<script>unwanted</script></div>')
        pytest.fail('Unexpected URL: ' + url)
    evidence, searched, errors = asyncio.run(agent(handler).retrieve('Ad troubleshooting feature flags'))
    assert not errors
    assert 'src/ad/docs/new-runbook.md' in searched
    assert ROOT + 'services/ad/' in searched
    assert any(item.link.endswith('#flags') for item in evidence)
    assert any('new-runbook.md#L' in item.link for item in evidence)
    assert all('unwanted' not in item.snippet and 'Navigation boilerplate' not in item.snippet for item in evidence)
    assert len(visited) == len(set(visited)) == 4


@pytest.mark.parametrize('href', ['https://evil.example/docs/demo/', '//evil.example/docs/demo/',
    '/docs/collector/', '/docs/demo/image.png', '/docs/demo/%2e%2e/private/',
    'https://opentelemetry.io:9999/docs/demo/', 'mailto:user@example.com'])
def test_out_of_scope_links(href):
    assert official_url(ROOT, href) is None


def test_canonical_urls():
    assert official_url(ROOT, 'services/ad/?utm=x#heading') == ROOT + 'services/ad/'
    assert official_url(ROOT, '/docs/demo') is None


def test_page_limit_is_reported():
    def handler(request):
        return httpx.Response(200, text='<main><p>Ad troubleshooting feature flags</p><a href="services/ad/">Ad</a></main>')
    evidence, searched, errors = asyncio.run(agent(handler, github_roots=(), max_web_pages=1).retrieve('Ad'))
    assert evidence and searched == [ROOT]
    assert any('page limit' in error for error in errors)


def test_failed_discovery_keeps_other_sources():
    def handler(request):
        if request.url.host == 'api.github.com':
            return httpx.Response(403)
        return httpx.Response(200, text='<main><p>Ad troubleshooting instructions</p></main>')
    evidence, searched, errors = asyncio.run(agent(handler).retrieve('troubleshooting'))
    assert evidence and searched == [ROOT]
    assert any('GitHub document discovery unavailable' in error for error in errors)


def test_timeout_preserves_completed_documents():
    async def handler(request):
        if str(request.url) == ROOT:
            return httpx.Response(200, text='<main><p>Ad troubleshooting feature flags</p><a href="slow/">Slow</a></main>')
        await asyncio.sleep(1)
        return httpx.Response(200)
    evidence, searched, errors = asyncio.run(agent(handler, github_roots=(), discovery_timeout=0.02).retrieve('Ad'))
    assert evidence and searched == [ROOT]
    assert any('time limit' in error for error in errors)


def test_sections_and_missing_body():
    docs, _ = parse_page('<nav>ignore</nav><main><h2 id="a">One</h2><p>First</p>'
                        '<h2 id="b">Two</h2><pre>command\nnext</pre></main>', ROOT)
    assert len(docs) == 2 and docs[0].link.endswith('#a') and docs[1].link.endswith('#b')
    assert 'command\nnext' in docs[1].text
    with pytest.raises(ValueError):
        parse_page('<nav>Not documentation</nav>', ROOT)


def test_truncated_tree_and_file_limit_reported():
    def handler(request):
        if '/git/trees/' in request.url.path:
            return httpx.Response(200, json={'truncated': True, 'tree': [
                {'path': 'src/ad/a.md', 'type': 'blob'}, {'path': 'src/ad/b.md', 'type': 'blob'}]})
        return httpx.Response(200, text='Ad instructions')
    evidence, searched, errors = asyncio.run(agent(handler, website_seeds=(), max_github_docs=1).retrieve('Ad'))
    assert evidence and len(searched) == 1
    assert len(errors) == 2


def test_feature_flag_row_keeps_name_and_behavior_together():
    docs, _ = parse_page(
        '<main><h2 id="flags">Flags</h2><table>'
        '<tr><td><code>adFailure</code></td><td>Ad Service</td>'
        '<td>GetAds returns an error one time in ten.</td></tr>'
        '<tr><td>adHighCpu</td><td>Ad Service</td><td>Raises CPU load.</td></tr>'
        '</table></main>', ROOT)
    assert [document.text for document in docs] == [
        'Flags',
        'adFailure Ad Service GetAds returns an error one time in ten.',
        'adHighCpu Ad Service Raises CPU load.',
    ]
    assert [document.offset for document in docs] == [0, 1, 2]
    assert all(document.link == ROOT + '#flags' for document in docs)


# ---- GitHub token, rate-limit message and discovery log (docs found nothing on Azure, Dec 7) ----
def test_github_token_is_sent_only_to_the_github_api():
    seen = {}
    def handler(request):
        seen.setdefault(request.url.host, set()).add(request.headers.get('authorization'))
        if request.url.host == 'api.github.com':
            if '/git/trees/' in request.url.path:
                return httpx.Response(200, json={'tree': [{'path': 'src/ad/README.md', 'type': 'blob', 'mode': '100644'}]})
            return httpx.Response(200, text='# Ad service\nGetAds returns ads.\n')
        return httpx.Response(200, text='<main><p>Ad service troubleshooting feature flags</p></main>')
    evidence, _, _ = asyncio.run(agent(handler, github_token='secret-token').retrieve('Ad service GetAds'))
    assert evidence
    assert seen['api.github.com'] == {'Bearer secret-token'}
    assert seen['opentelemetry.io'] == {None}


def test_github_rate_limit_is_named_and_suggests_a_token():
    def handler(request):
        if request.url.host == 'api.github.com':
            return httpx.Response(403, json={'message': 'API rate limit exceeded'})
        return httpx.Response(200, text='<main><p>Ad troubleshooting</p></main>')
    _, _, errors = asyncio.run(agent(handler).retrieve('troubleshooting'))
    assert 'GitHub API rate limit reached; set GITHUB_TOKEN for the docs agent' in errors
    _, _, errors = asyncio.run(agent(handler, github_token='t').retrieve('troubleshooting'))
    assert 'GitHub API rate limit reached' in errors


def test_settings_never_show_the_github_token(monkeypatch):
    monkeypatch.setenv('GITHUB_TOKEN', 'ghp-should-not-appear')
    settings = Settings.from_env()
    assert settings.github_token == 'ghp-should-not-appear' and 'ghp-should-not-appear' not in repr(settings)


def test_discovery_writes_a_summary_line(caplog):
    caplog.set_level('INFO', logger='docs_agent')
    def handler(request):
        if request.url.host == 'api.github.com':
            return httpx.Response(429)
        return httpx.Response(200, text='<main><p>Ad troubleshooting feature flags</p></main>')
    asyncio.run(agent(handler).retrieve('Ad troubleshooting'))
    assert 'stage=discovery documents=1 github=0 web=1' in caplog.text
    assert 'github_token=not_set' in caplog.text and 'stage=ranking excerpts=' in caplog.text
    assert 'gap=GitHub API rate limit reached' in caplog.text
