// The showcase server: one small Go program that serves a world's showcase site.
//
// The site's pages, data and pictures are built into the binary (site/). Video and the 3D map are
// too large for git: media.json lists them, each with where to fetch it and its SHA-256.
//
//   - The map (an archive of many small files) is kept on the volume (DATA_DIR, /data by default),
//     fetched and unpacked in the background on start; /map/ fills in once it lands.
//   - Each video is answered from its URL, passed through with its range, unless a copy is on the
//     volume. The edge in front caches whole files, so the store is read about once a file.
//
// BlueMap's map files are stored gzipped (x.prbm.gz); a request for x.prbm gets the .gz with
// Content-Encoding: gzip, the way BlueMap's own web server answers.
package main

import (
	"archive/tar"
	"context"
	"crypto/sha256"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"log"
	"mime"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

//go:embed all:site
var siteFS embed.FS

//go:embed media.json
var manifestJSON []byte

// File is one file the site needs on the volume.
type File struct {
	Path   string `json:"path"`   // where it is served, e.g. media/film/01-1080.mp4
	URL    string `json:"url"`    // where to fetch it
	SHA256 string `json:"sha256"` // of the file's bytes
	Size   int64  `json:"size"`
}

// Archive is a tar, possibly fetched in parts, unpacked under its Path (e.g. map/).
type Archive struct {
	Path   string   `json:"path"`
	Parts  []string `json:"parts"`
	SHA256 string   `json:"sha256"` // of the whole tar
	Size   int64    `json:"size"`
	Strip  int      `json:"strip"`
}

type Manifest struct {
	Files    []File    `json:"files"`
	Archives []Archive `json:"archives"`
}

type syncState struct {
	mu      sync.Mutex
	Started time.Time `json:"started"`
	Done    bool      `json:"done"`
	Have    int       `json:"have"`
	Want    int       `json:"want"`
	Bytes   int64     `json:"bytes"`
	Errors  []string  `json:"errors,omitempty"`
	// Token says whether MEDIA_TOKEN is set (never its value), so a private repository's media can be checked.
	Token bool `json:"token"`
}

var state = &syncState{Started: time.Now(), Token: os.Getenv("MEDIA_TOKEN") != ""}

func main() {
	dataDir := envOr("DATA_DIR", "/data")
	port := envOr("PORT", "8080")
	var m Manifest
	if err := json.Unmarshal(manifestJSON, &m); err != nil {
		log.Fatalf("media.json: %v", err)
	}
	log.Printf("media: MEDIA_TOKEN set: %v", state.Token)
	go func() {
		for {
			if err := syncAll(dataDir, m); err != nil {
				log.Printf("sync: %v; trying again in 5 minutes", err)
				time.Sleep(5 * time.Minute)
				continue
			}
			return
		}
	}()
	site, _ := fs.Sub(siteFS, "site")
	log.Printf("serving on :%s, media from %s", port, dataDir)
	log.Fatal(http.ListenAndServe(":"+port, handler(site, dataDir, m)))
}

func envOr(k, d string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return d
}

func handler(site fs.FS, dataDir string, m Manifest) http.Handler {
	remote := map[string]File{}
	for _, f := range m.Files {
		remote[f.Path] = f
	}
	pages := http.FileServer(http.FS(site))
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "ok\n") })
	mux.HandleFunc("/sync.json", func(w http.ResponseWriter, r *http.Request) {
		state.mu.Lock()
		defer state.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		json.NewEncoder(w).Encode(state)
	})
	vol := func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		rel := path.Clean(strings.TrimPrefix(r.URL.Path, "/"))
		if strings.HasSuffix(r.URL.Path, "/") {
			rel = path.Join(rel, "index.html")
		}
		if rel == "." || strings.HasPrefix(rel, "..") {
			http.NotFound(w, r)
			return
		}
		file := filepath.Join(dataDir, filepath.FromSlash(rel))
		if f, ok := remote[rel]; ok && !stampOK(file, f.SHA256) {
			passThrough(w, r, f)
			return
		}
		serveVolume(w, r, file, rel)
	}
	mux.HandleFunc("/media/", vol)
	mux.HandleFunc("/map/", vol)
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		p := r.URL.Path
		switch {
		case p == "/" || strings.HasSuffix(p, ".html"):
			w.Header().Set("Cache-Control", "no-cache")
		case strings.HasPrefix(p, "/data/"):
			w.Header().Set("Cache-Control", "public, max-age=300")
		default:
			w.Header().Set("Cache-Control", "public, max-age=86400")
		}
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "strict-origin-when-cross-origin")
		pages.ServeHTTP(w, r)
	})
	return mux
}

func serveVolume(w http.ResponseWriter, r *http.Request, file, rel string) {
	ct := mime.TypeByExtension(path.Ext(rel))
	f, err := os.Open(file)
	if errors.Is(err, os.ErrNotExist) {
		// BlueMap keeps map files gzipped.
		if gz, err2 := os.Open(file + ".gz"); err2 == nil {
			defer gz.Close()
			w.Header().Set("Content-Encoding", "gzip")
			if ct == "" {
				ct = "application/octet-stream"
			}
			w.Header().Set("Content-Type", ct)
			w.Header().Set("Cache-Control", "public, max-age=3600")
			st, _ := gz.Stat()
			http.ServeContent(w, r, "", st.ModTime(), gz)
			return
		}
		if strings.HasPrefix(rel, "map/maps/") && strings.HasSuffix(rel, ".json") {
			// Live data (players, markers) the static map does not have: an empty answer, not an error.
			w.Header().Set("Content-Type", "application/json")
			io.WriteString(w, "{}")
			return
		}
		http.NotFound(w, r)
		return
	}
	if err != nil {
		http.Error(w, "not available", http.StatusServiceUnavailable)
		return
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || st.IsDir() {
		http.NotFound(w, r)
		return
	}
	if ct != "" {
		w.Header().Set("Content-Type", ct)
	}
	if strings.HasPrefix(rel, "media/") {
		w.Header().Set("Cache-Control", "public, max-age=86400")
	} else {
		w.Header().Set("Cache-Control", "public, max-age=3600")
	}
	http.ServeContent(w, r, "", st.ModTime(), f)
}

func init() {
	mime.AddExtensionType(".mp4", "video/mp4")
	mime.AddExtensionType(".prbm", "application/octet-stream")
	mime.AddExtensionType(".json", "application/json")
	mime.AddExtensionType(".woff2", "font/woff2")
}

// syncAll brings the volume to what the manifest lists. Files already there with the right hash are
// kept (their hash is remembered in a .sha256 file beside them, so a restart does not reread them).
func syncAll(dataDir string, m Manifest) error {
	state.mu.Lock()
	state.Want = len(m.Files) + len(m.Archives)
	state.Have, state.Errors = 0, nil
	state.mu.Unlock()
	var failed int
	for _, f := range m.Files {
		if os.Getenv("MEDIA_LOCAL") != "true" {
			bump() // answered from its URL
			continue
		}
		if err := syncFile(dataDir, f); err != nil {
			failed++
			note(fmt.Sprintf("%s: %v", f.Path, err))
			continue
		}
		bump()
	}
	for _, a := range m.Archives {
		if err := syncArchive(dataDir, a); err != nil {
			failed++
			note(fmt.Sprintf("%s: %v", a.Path, err))
			continue
		}
		bump()
	}
	if failed > 0 {
		return fmt.Errorf("%d of %d failed", failed, len(m.Files)+len(m.Archives))
	}
	state.mu.Lock()
	state.Done = true
	state.mu.Unlock()
	log.Printf("sync: every file is here")
	return nil
}

func note(s string) {
	log.Print("sync: ", s)
	state.mu.Lock()
	state.Errors = append(state.Errors, s)
	state.mu.Unlock()
}

func bump() {
	state.mu.Lock()
	state.Have++
	state.mu.Unlock()
}

func stampOK(dst, sum string) bool {
	b, err := os.ReadFile(dst + ".sha256")
	if err != nil || strings.TrimSpace(string(b)) != sum {
		return false
	}
	_, err = os.Stat(dst)
	return err == nil
}

func syncFile(dataDir string, f File) error {
	dst := filepath.Join(dataDir, filepath.FromSlash(f.Path))
	if stampOK(dst, f.SHA256) {
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
		return err
	}
	tmp := dst + ".part"
	out, err := os.Create(tmp)
	if err != nil {
		return err
	}
	h := sha256.New()
	err = fetch(f.URL, io.MultiWriter(out, h))
	if cerr := out.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		os.Remove(tmp)
		return err
	}
	if got := hex.EncodeToString(h.Sum(nil)); got != f.SHA256 {
		os.Remove(tmp)
		return fmt.Errorf("sha256 %s, want %s", got, f.SHA256)
	}
	if err := os.Rename(tmp, dst); err != nil {
		return err
	}
	log.Printf("sync: %s", f.Path)
	return os.WriteFile(dst+".sha256", []byte(f.SHA256+"\n"), 0o644)
}

// syncArchive unpacks a tar into a fresh directory beside the old one, checks the whole tar's hash,
// then swaps it in, so the map being served is never half old and half new.
func syncArchive(dataDir string, a Archive) error {
	dst := filepath.Join(dataDir, filepath.FromSlash(strings.TrimSuffix(a.Path, "/")))
	if stampOK(dst, a.SHA256) {
		return nil
	}
	// The volume has room for one map, so the old one goes first; /map/ is empty while the new
	// one unpacks.
	os.Remove(dst + ".sha256")
	os.RemoveAll(dst)
	next := dst + ".next"
	os.RemoveAll(next)
	if err := os.MkdirAll(next, 0o755); err != nil {
		return err
	}
	pr, pw := io.Pipe()
	h := sha256.New()
	go func() {
		for _, u := range a.Parts {
			if err := fetch(u, pw); err != nil {
				pw.CloseWithError(err)
				return
			}
		}
		pw.Close()
	}()
	tee := io.TeeReader(pr, h)
	tr := tar.NewReader(tee)
	for {
		hdr, err := tr.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			pr.CloseWithError(err)
			return err
		}
		name := hdr.Name
		parts := strings.Split(strings.Trim(name, "/"), "/")
		if len(parts) <= a.Strip {
			continue
		}
		rel := path.Clean(strings.Join(parts[a.Strip:], "/"))
		if strings.HasPrefix(rel, "..") || path.IsAbs(rel) {
			return fmt.Errorf("unsafe path %q", name)
		}
		p := filepath.Join(next, filepath.FromSlash(rel))
		switch hdr.Typeflag {
		case tar.TypeDir:
			os.MkdirAll(p, 0o755)
		case tar.TypeReg:
			os.MkdirAll(filepath.Dir(p), 0o755)
			out, err := os.Create(p)
			if err != nil {
				return err
			}
			_, err = io.Copy(out, tr)
			out.Close()
			if err != nil {
				return err
			}
		}
	}
	io.Copy(io.Discard, tee) // the tar's end blocks and padding, through the hash, so it covers every byte
	if got := hex.EncodeToString(h.Sum(nil)); got != a.SHA256 {
		os.RemoveAll(next)
		return fmt.Errorf("sha256 %s, want %s", got, a.SHA256)
	}
	if err := os.Rename(next, dst); err != nil {
		return err
	}
	log.Printf("sync: %s unpacked", a.Path)
	return os.WriteFile(dst+".sha256", []byte(a.SHA256+"\n"), 0o644)
}

var client = &http.Client{Timeout: 0}

// Media in a private repository's release: with MEDIA_TOKEN set (a read-only token held as the zone's
// secret), a release download URL (https://github.com/<owner>/<repo>/releases/download/<tag>/<name>)
// is fetched through GitHub's asset API with the token. GitHub answers with a redirect to a signed
// address on another host, which the client follows without the token.
var (
	assetMu  sync.Mutex
	assetIDs = map[string]string{} // "<owner>/<repo>/<tag>/<name>" -> API URL
	apiBase  = "https://api.github.com"
)

func mediaRequest(ctx context.Context, method, url string) (*http.Request, error) {
	tok := os.Getenv("MEDIA_TOKEN")
	const pre = "https://github.com/"
	if tok == "" || !strings.HasPrefix(url, pre) {
		return http.NewRequestWithContext(ctx, method, url, nil)
	}
	parts := strings.Split(strings.TrimPrefix(url, pre), "/")
	if len(parts) != 6 || parts[2] != "releases" || parts[3] != "download" {
		return http.NewRequestWithContext(ctx, method, url, nil)
	}
	owner, repo, tag, name := parts[0], parts[1], parts[4], parts[5]
	api, err := assetURL(ctx, tok, owner, repo, tag, name)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, method, api, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+tok)
	req.Header.Set("Accept", "application/octet-stream")
	return req, nil
}

func assetURL(ctx context.Context, tok, owner, repo, tag, name string) (string, error) {
	key := owner + "/" + repo + "/" + tag + "/" + name
	assetMu.Lock()
	u, ok := assetIDs[key]
	assetMu.Unlock()
	if ok {
		return u, nil
	}
	// One listing fills the map for every asset of the release, 100 a page.
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, fmt.Sprintf("%s/repos/%s/%s/releases/tags/%s", apiBase, owner, repo, tag), nil)
	var rel struct {
		ID int64 `json:"id"`
	}
	if err := getJSON(req, tok, &rel); err != nil {
		return "", err
	}
	for page := 1; page <= 50; page++ {
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, fmt.Sprintf("%s/repos/%s/%s/releases/%d/assets?per_page=100&page=%d", apiBase, owner, repo, rel.ID, page), nil)
		var assets []struct {
			Name string `json:"name"`
			URL  string `json:"url"`
		}
		if err := getJSON(req, tok, &assets); err != nil {
			return "", err
		}
		assetMu.Lock()
		for _, a := range assets {
			assetIDs[owner+"/"+repo+"/"+tag+"/"+a.Name] = a.URL
		}
		u, ok = assetIDs[key]
		assetMu.Unlock()
		if ok {
			return u, nil
		}
		if len(assets) < 100 {
			break
		}
	}
	return "", fmt.Errorf("release %s of %s/%s has no asset %s", tag, owner, repo, name)
}

func getJSON(req *http.Request, tok string, v any) error {
	req.Header.Set("Authorization", "Bearer "+tok)
	req.Header.Set("Accept", "application/vnd.github+json")
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("GitHub answered %s", resp.Status)
	}
	return json.NewDecoder(resp.Body).Decode(v)
}

// passThrough answers a video from where media.json says it is, with the visitor's range, so the
// server needs no disk for video. The answer may be cached at the edge: its URL names its content.
func passThrough(w http.ResponseWriter, r *http.Request, f File) {
	req, err := mediaRequest(r.Context(), r.Method, f.URL)
	if err != nil {
		log.Printf("media %s: %v", f.Path, err)
		http.Error(w, "not available", http.StatusBadGateway)
		return
	}
	if rg := r.Header.Get("Range"); rg != "" {
		req.Header.Set("Range", rg)
	}
	resp, err := client.Do(req)
	if err != nil {
		log.Printf("media %s: %v", f.Path, err)
		http.Error(w, "not available", http.StatusBadGateway)
		return
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusPartialContent {
		log.Printf("media %s: the store answered %s", f.Path, resp.Status)
		http.Error(w, "not available", http.StatusBadGateway)
		return
	}
	h := w.Header()
	for _, k := range []string{"Content-Length", "Content-Range", "Last-Modified", "ETag"} {
		if v := resp.Header.Get(k); v != "" {
			h.Set(k, v)
		}
	}
	ct := mime.TypeByExtension(path.Ext(f.Path))
	if ct == "" {
		ct = "application/octet-stream"
	}
	h.Set("Content-Type", ct)
	h.Set("Accept-Ranges", "bytes")
	h.Set("Cache-Control", "public, max-age=86400")
	w.WriteHeader(resp.StatusCode)
	if r.Method != http.MethodHead {
		io.Copy(w, resp.Body)
	}
}

func fetch(url string, w io.Writer) error {
	var last error
	for try := 0; try < 4; try++ {
		if try > 0 {
			time.Sleep(time.Duration(try*try) * 10 * time.Second)
		}
		req, err := mediaRequest(context.Background(), http.MethodGet, url)
		if err != nil {
			return err
		}
		resp, err := client.Do(req)
		if err != nil {
			last = err
			continue
		}
		if resp.StatusCode != http.StatusOK {
			resp.Body.Close()
			last = fmt.Errorf("GET %s: %s", url, resp.Status)
			continue
		}
		n, err := io.Copy(w, resp.Body)
		resp.Body.Close()
		state.mu.Lock()
		state.Bytes += n
		state.mu.Unlock()
		if err != nil {
			return err // a partly written stream cannot be retried from here
		}
		return nil
	}
	return last
}
