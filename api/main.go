package main

import (
	"encoding/json"
	"log"
	"net/http"
	"os"
	"sort"
	"strconv"
	"strings"
)

var store *Store

// ---- response shapes -------------------------------------------------------

type HotelListItem struct {
	ID          string   `json:"id"`
	Name        string   `json:"name"`
	Address     string   `json:"address"`
	Lat         *float64 `json:"lat"`
	Lon         *float64 `json:"lon"`
	Stars       string   `json:"stars"`
	SourceCount int      `json:"source_count"`
	Confidence  float64  `json:"confidence"`
	MatchStage  string   `json:"match_stage"`
	Thumbnail   string   `json:"thumbnail,omitempty"`
}

type MatchInfo struct {
	Stage         string `json:"stage"`
	Method        string `json:"method"`
	NameCos       string `json:"name_cosine,omitempty"`
	AddrCos       string `json:"address_cosine,omitempty"`
	AmenCos       string `json:"amenity_cosine,omitempty"`
	CombinedScore string `json:"combined_score,omitempty"`
	DistanceM     string `json:"distance_m,omitempty"`
	AIReason      string `json:"ai_reason,omitempty"`
}

type RoomOut struct {
	CanonicalRoomID string         `json:"canonical_room_id"`
	Name            string         `json:"name"`
	Status          string         `json:"status"` // matched | only_a | only_b
	Confidence      float64        `json:"confidence"`
	MatchScore      string         `json:"match_score,omitempty"`
	SourceRoomA     *RoomRef       `json:"source_room_a,omitempty"`
	SourceRoomB     *RoomRef       `json:"source_room_b,omitempty"`
	Attributes      RoomAttributes `json:"attributes"`
}

type RoomRef struct {
	RoomID string `json:"room_id"`
	Name   string `json:"name"`
}

type NearMiss struct {
	OtherSourceID string `json:"other_source_id"`
	OtherName     string `json:"other_name"`
	Side          string `json:"other_side"` // "A" or "B"
	CombinedScore string `json:"combined_score"`
	DistanceM     string `json:"distance_m"`
	Verdict       string `json:"verdict"` // pending | different
	Reason        string `json:"reason,omitempty"`
}

type HotelDetail struct {
	ID         string         `json:"id"`
	Name       string         `json:"name"`
	Address    string         `json:"address"`
	Lat        *float64       `json:"lat"`
	Lon        *float64       `json:"lon"`
	Stars      string         `json:"stars"`
	Amenities  []string       `json:"amenities"`
	Images     []string       `json:"images"`
	Confidence float64        `json:"confidence"`
	Match      MatchInfo      `json:"match"`
	Sources    SourcesOut     `json:"sources"`
	Rooms      []RoomOut      `json:"rooms"`
	NearMisses []NearMiss     `json:"near_misses"`
}

type SourcesOut struct {
	SupplierA *SourceHotel `json:"supplier_a"`
	SupplierB *SourceHotel `json:"supplier_b"`
}

// ---- handlers --------------------------------------------------------------

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Access-Control-Allow-Origin", "*")
	w.WriteHeader(code)
	enc := json.NewEncoder(w)
	enc.SetIndent("", "  ")
	_ = enc.Encode(v)
}

// stageOrder ranks a canonical hotel by which matching algorithm produced it,
// so browse/pagination surfaces the most trustworthy matches first:
//   0 exact-name  ->  1 fuzzy-geo  ->  2 ai/human review  ->  3 single-source
func stageOrder(c *Canonical) int {
	switch c.MatchMethod {
	case "exact_name":
		return 0
	case "fuzzy_geo":
		return 1
	case "ai_review", "human_review", "review":
		return 2
	default: // single_source
		return 3
	}
}

func handleList(w http.ResponseWriter, r *http.Request) {
	q := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("search")))
	limit := 24
	if l := r.URL.Query().Get("limit"); l != "" {
		if n, err := strconv.Atoi(l); err == nil && n > 0 {
			limit = n
		}
	}
	offset := 0
	if o := r.URL.Query().Get("offset"); o != "" {
		if n, err := strconv.Atoi(o); err == nil && n >= 0 {
			offset = n
		}
	}

	type scored struct {
		c    *Canonical
		rank int // search relevance: 0 name-prefix, 1 name-contains, 2 addr, 3 browse
	}
	var results []scored
	for _, c := range store.Canon {
		if q == "" {
			results = append(results, scored{c, 3})
			continue
		}
		name := strings.ToLower(c.Name)
		addr := strings.ToLower(c.Address)
		switch {
		case strings.HasPrefix(name, q):
			results = append(results, scored{c, 0})
		case strings.Contains(name, q):
			results = append(results, scored{c, 1})
		case strings.Contains(addr, q):
			results = append(results, scored{c, 2})
		}
	}
	sort.SliceStable(results, func(i, j int) bool {
		if results[i].rank != results[j].rank {
			return results[i].rank < results[j].rank
		}
		// tier by which algorithm matched: exact > fuzzy > ai/review > single
		si, sj := stageOrder(results[i].c), stageOrder(results[j].c)
		if si != sj {
			return si < sj
		}
		// within a tier, higher confidence first
		if results[i].c.Confidence != results[j].c.Confidence {
			return results[i].c.Confidence > results[j].c.Confidence
		}
		return results[i].c.Name < results[j].c.Name
	})

	total := len(results)
	// pagination window
	if offset > total {
		offset = total
	}
	end := offset + limit
	if end > total {
		end = total
	}
	results = results[offset:end]
	items := make([]HotelListItem, 0, len(results))
	for _, s := range results {
		c := s.c
		thumb := ""
		if len(c.Images) > 0 {
			thumb = c.Images[0]
		}
		items = append(items, HotelListItem{
			ID: c.ID, Name: c.Name, Address: c.Address, Lat: c.Lat, Lon: c.Lon,
			Stars: c.Stars, SourceCount: c.SourceCount, Confidence: c.Confidence,
			MatchStage: c.MatchStage, Thumbnail: thumb,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"query": q, "count": len(items), "total_matches": total,
		"offset": offset, "limit": limit,
		"hotels": items,
	})
}

func handleDetail(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	c, ok := store.CanonByID[id]
	if !ok {
		writeJSON(w, http.StatusNotFound, map[string]string{
			"error": "hotel not found", "id": id})
		return
	}

	var srcA, srcB *SourceHotel
	if c.SourceIDA != "" {
		srcA = store.SrcA[c.SourceIDA]
	}
	if c.SourceIDB != "" {
		srcB = store.SrcB[c.SourceIDB]
	}

	detail := HotelDetail{
		ID: c.ID, Name: c.Name, Address: c.Address, Lat: c.Lat, Lon: c.Lon,
		Stars: c.Stars, Amenities: c.Amenities, Images: c.Images,
		Confidence: c.Confidence,
		Match: MatchInfo{
			Stage: c.MatchStage, Method: c.MatchMethod, NameCos: c.NameCos,
			AddrCos: c.AddrCos, AmenCos: c.AmenCos, CombinedScore: c.CombinedScr,
			DistanceM: c.DistanceM, AIReason: c.AIReason,
		},
		Sources:    SourcesOut{SupplierA: srcA, SupplierB: srcB},
		Rooms:      buildRooms(c),
		NearMisses: buildNearMisses(c),
	}
	writeJSON(w, http.StatusOK, detail)
}

func buildRooms(c *Canonical) []RoomOut {
	out := []RoomOut{}
	if c.SourceCount == 2 {
		for _, cr := range store.CanonRooms[c.ID] {
			ro := RoomOut{
				CanonicalRoomID: cr.CanonicalRoomID, Name: cr.MergedName,
				Status: cr.Status, Confidence: cr.Confidence,
				MatchScore: cr.RoomScore,
				Attributes: NormalizeRoom(cr.MergedName, cr.NameA, cr.NameB),
			}
			if cr.RoomIDA != "" {
				ro.SourceRoomA = &RoomRef{RoomID: cr.RoomIDA, Name: cr.NameA}
			}
			if cr.RoomIDB != "" {
				ro.SourceRoomB = &RoomRef{RoomID: cr.RoomIDB, Name: cr.NameB}
			}
			out = append(out, ro)
		}
		return out
	}
	// single-source hotel: rooms straight from its supplier feed
	if c.SourceIDA != "" {
		for _, rm := range store.RoomsA[c.SourceIDA] {
			out = append(out, RoomOut{
				CanonicalRoomID: c.ID + "#" + rm.RoomID, Name: rm.Name,
				Status: "only_a", Confidence: 1.0,
				SourceRoomA: &RoomRef{RoomID: rm.RoomID, Name: rm.Name},
				Attributes:  NormalizeRoom(rm.Name, rm.Amenities),
			})
		}
	}
	if c.SourceIDB != "" {
		for _, rm := range store.RoomsB[c.SourceIDB] {
			out = append(out, RoomOut{
				CanonicalRoomID: c.ID + "#" + rm.RoomID, Name: rm.Name,
				Status: "only_b", Confidence: 1.0,
				SourceRoomB: &RoomRef{RoomID: rm.RoomID, Name: rm.Name},
				Attributes:  NormalizeRoom(rm.Name, rm.Amenities),
			})
		}
	}
	return out
}

// near-miss = other supplier hotels that were considered against this one but
// NOT merged (pending or judged different). Uses the review queue + AI verdict.
func buildNearMisses(c *Canonical) []NearMiss {
	out := []NearMiss{}
	seen := map[string]bool{}

	add := func(rr *ReviewRow) {
		// skip the pair that actually formed this hotel
		if rr.A == c.SourceIDA && rr.B == c.SourceIDB {
			return
		}
		key := rr.A + "|" + rr.B
		if seen[key] {
			return
		}
		verdict := strings.TrimSpace(store.AIVerdict[key])
		if strings.EqualFold(rr.Decision, "same") ||
			strings.EqualFold(verdict, "same") {
			return // it merged elsewhere; not a near-miss for this page
		}
		if verdict == "" {
			verdict = "pending"
		}
		var side, otherID, otherName string
		if rr.A == c.SourceIDA {
			side, otherID, otherName = "B", rr.B, rr.NameB
		} else {
			side, otherID, otherName = "A", rr.A, rr.NameA
		}
		seen[key] = true
		out = append(out, NearMiss{
			OtherSourceID: otherID, OtherName: otherName, Side: side,
			CombinedScore: rr.CombinedScr, DistanceM: rr.DistanceM,
			Verdict: verdict, Reason: store.AIReason[key],
		})
	}

	if c.SourceIDA != "" {
		for _, rr := range store.ReviewByA[c.SourceIDA] {
			add(rr)
		}
	}
	if c.SourceIDB != "" {
		for _, rr := range store.ReviewByB[c.SourceIDB] {
			add(rr)
		}
	}
	return out
}

func main() {
	dataDir := os.Getenv("HOTELS_DATA_DIR")
	if dataDir == "" {
		dataDir = ".." // repo root when running from api/
	}
	addr := os.Getenv("ADDR")
	if addr == "" {
		addr = ":8080"
	}

	var err error
	store, err = LoadStore(dataDir)
	if err != nil {
		log.Fatalf("failed to load data from %q: %v", dataDir, err)
	}
	log.Printf("loaded %d canonical hotels from %s", len(store.Canon), dataDir)

	mux := http.NewServeMux()
	mux.HandleFunc("GET /hotels", handleList)
	mux.HandleFunc("GET /hotels/{id}", handleDetail)
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{
			"status": "ok", "hotels": len(store.Canon)})
	})
	mux.Handle("GET /", http.FileServer(http.Dir("static")))

	log.Printf("listening on http://localhost%s", addr)
	log.Fatal(http.ListenAndServe(addr, mux))
}
