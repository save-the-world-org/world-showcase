package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"testing/fstest"
	"time"
)

func sum(b []byte) string { h := sha256.Sum256(b); return hex.EncodeToString(h[:]) }

func TestServesPagesMediaAndGzippedMapFiles(t *testing.T) {
	dir := t.TempDir()
	os.MkdirAll(filepath.Join(dir, "media"), 0o755)
	os.WriteFile(filepath.Join(dir, "media", "a.mp4"), []byte("0123456789"), 0o644)
	os.MkdirAll(filepath.Join(dir, "map", "maps", "world"), 0o755)
	var gz bytes.Buffer
	zw := gzip.NewWriter(&gz)
	zw.Write([]byte("tile"))
	zw.Close()
	os.WriteFile(filepath.Join(dir, "map", "maps", "world", "t.prbm.gz"), gz.Bytes(), 0o644)
	site := fstest.MapFS{"index.html": {Data: []byte("<h1>hi</h1>")}}
	srv := httptest.NewServer(handler(site, dir, Manifest{}))
	defer srv.Close()

	get := func(p string, hdr map[string]string) *http.Response {
		req, _ := http.NewRequest("GET", srv.URL+p, nil)
		for k, v := range hdr {
			req.Header.Set(k, v)
		}
		req.Header.Set("Accept-Encoding", "identity")
		resp, err := http.DefaultTransport.RoundTrip(req)
		if err != nil {
			t.Fatal(err)
		}
		return resp
	}
	if r := get("/", nil); r.StatusCode != 200 {
		t.Fatalf("/: %d", r.StatusCode)
	}
	r := get("/media/a.mp4", map[string]string{"Range": "bytes=2-4"})
	b, _ := io.ReadAll(r.Body)
	if r.StatusCode != 206 || string(b) != "234" || r.Header.Get("Content-Type") != "video/mp4" {
		t.Fatalf("range: %d %q %s", r.StatusCode, b, r.Header.Get("Content-Type"))
	}
	if r.Header.Get("Cache-Control") == "" {
		t.Fatal("no cache header on media")
	}
	r = get("/map/maps/world/t.prbm", nil)
	b, _ = io.ReadAll(r.Body)
	if r.StatusCode != 200 || r.Header.Get("Content-Encoding") != "gzip" || !bytes.Equal(b, gz.Bytes()) {
		t.Fatalf("gz: %d %s", r.StatusCode, r.Header.Get("Content-Encoding"))
	}
	if r := get("/map/maps/world/live/players.json", nil); r.StatusCode != 200 {
		t.Fatalf("live json: %d", r.StatusCode)
	}
	if r := get("/media/../../etc/passwd", nil); r.StatusCode == 200 {
		t.Fatal("escaped the volume")
	}
	req, _ := http.NewRequest("POST", srv.URL+"/media/a.mp4", nil)
	if r, _ := http.DefaultClient.Do(req); r.StatusCode != http.StatusMethodNotAllowed {
		t.Fatalf("POST: %d", r.StatusCode)
	}
}

func TestSyncFetchesChecksAndUnpacks(t *testing.T) {
	video := []byte("not really a video")
	var tb bytes.Buffer
	tw := tar.NewWriter(&tb)
	tw.WriteHeader(&tar.Header{Name: "web/", Typeflag: tar.TypeDir, Mode: 0o755})
	tw.WriteHeader(&tar.Header{Name: "web/index.html", Typeflag: tar.TypeReg, Mode: 0o644, Size: 3})
	tw.Write([]byte("map"))
	tw.Close()
	tb.Write(make([]byte, 10240-tb.Len()%10240)) // tar's record padding, as GNU tar writes it
	whole := tb.Bytes()
	half := len(whole) / 2
	files := map[string][]byte{"/v.mp4": video, "/m.1": whole[:half], "/m.2": whole[half:]}
	src := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, ok := files[r.URL.Path]
		if !ok {
			http.NotFound(w, r)
			return
		}
		w.Write(b)
	}))
	dir := t.TempDir()
	m := Manifest{
		Files:    []File{{Path: "media/film/v.mp4", URL: src.URL + "/v.mp4", SHA256: sum(video)}},
		Archives: []Archive{{Path: "map", Parts: []string{src.URL + "/m.1", src.URL + "/m.2"}, SHA256: sum(whole), Strip: 1}},
	}
	t.Setenv("MEDIA_LOCAL", "true")
	if err := syncAll(dir, m); err != nil {
		t.Fatal(err)
	}
	if b, _ := os.ReadFile(filepath.Join(dir, "media", "film", "v.mp4")); !bytes.Equal(b, video) {
		t.Fatal("video not fetched")
	}
	if b, _ := os.ReadFile(filepath.Join(dir, "map", "index.html")); string(b) != "map" {
		t.Fatal("map not unpacked")
	}
	// A rerun fetches nothing: the stamps say every file is current.
	src.Close()
	if err := syncAll(dir, m); err != nil {
		t.Fatalf("rerun refetched: %v", err)
	}
}

func TestSyncRefusesAWrongHash(t *testing.T) {
	src := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.Write([]byte("x")) }))
	defer src.Close()
	dir := t.TempDir()
	t.Setenv("MEDIA_LOCAL", "true")
	bad := Manifest{Files: []File{{Path: "media/x.mp4", URL: src.URL + "/x", SHA256: sum([]byte("other"))}}}
	if err := syncAll(dir, bad); err == nil {
		t.Fatal("bad hash accepted")
	}
	if _, err := os.Stat(filepath.Join(dir, "media", "x.mp4")); err == nil {
		t.Fatal("bad file kept")
	}
}

func TestVideoPassesThroughWithItsRange(t *testing.T) {
	body := []byte("0123456789abcdef")
	store := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/release/v-1.mp4" {
			http.NotFound(w, r)
			return
		}
		http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(body))
	}))
	defer store.Close()
	m := Manifest{Files: []File{{Path: "media/film/v.mp4", URL: store.URL + "/release/v-1.mp4", SHA256: sum(body)}}}
	srv := httptest.NewServer(handler(fstest.MapFS{}, t.TempDir(), m))
	defer srv.Close()
	req, _ := http.NewRequest("GET", srv.URL+"/media/film/v.mp4", nil)
	req.Header.Set("Range", "bytes=10-13")
	r, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	b, _ := io.ReadAll(r.Body)
	if r.StatusCode != 206 || string(b) != "abcd" || r.Header.Get("Content-Type") != "video/mp4" || r.Header.Get("Content-Range") != "bytes 10-13/16" {
		t.Fatalf("got %d %q %s %s", r.StatusCode, b, r.Header.Get("Content-Type"), r.Header.Get("Content-Range"))
	}
	if r, _ := http.Get(srv.URL + "/media/film/other.mp4"); r.StatusCode != 404 {
		t.Fatalf("unlisted: %d", r.StatusCode)
	}
}

func TestPrivateReleaseAssetWithToken(t *testing.T) {
	body := []byte("private film bytes")
	var store *httptest.Server
	store = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/repos/o/r/releases/tags/media":
			if r.Header.Get("Authorization") != "Bearer tok" {
				http.Error(w, "no", 401)
				return
			}
			w.Write([]byte(`{"id": 7}`))
		case r.URL.Path == "/repos/o/r/releases/7/assets":
			w.Write([]byte(`[{"name": "film-1-abc.mp4", "url": "` + store.URL + `/repos/o/r/releases/assets/99"}]`))
		case r.URL.Path == "/repos/o/r/releases/assets/99":
			if r.Header.Get("Authorization") != "Bearer tok" || r.Header.Get("Accept") != "application/octet-stream" {
				http.Error(w, "no", 401)
				return
			}
			http.Redirect(w, r, store.URL+"/signed/film", http.StatusFound)
		case r.URL.Path == "/signed/film":
			http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(body))
		default:
			http.NotFound(w, r)
		}
	}))
	defer store.Close()
	apiBase = store.URL
	t.Setenv("MEDIA_TOKEN", "tok")
	m := Manifest{Files: []File{{Path: "media/film/1.mp4", URL: "https://github.com/o/r/releases/download/media/film-1-abc.mp4", SHA256: sum(body)}}}
	srv := httptest.NewServer(handler(fstest.MapFS{}, t.TempDir(), m))
	defer srv.Close()
	req, _ := http.NewRequest("GET", srv.URL+"/media/film/1.mp4", nil)
	req.Header.Set("Range", "bytes=8-11")
	r, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	b, _ := io.ReadAll(r.Body)
	if r.StatusCode != 206 || string(b) != "film" {
		t.Fatalf("got %d %q", r.StatusCode, b)
	}
}
