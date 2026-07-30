package main

// Data loading + in-memory store for the canonical hotels layer.
// All artifacts are the CSV outputs of the matching pipeline (../out/*)
// plus the raw supplier files (../supplier_*.csv, ../rooms_*.csv).

import (
	"encoding/csv"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// ---- raw records -----------------------------------------------------------

type SourceHotel struct {
	ID        string   `json:"id"`
	Name      string   `json:"name"`
	Address   string   `json:"address"`
	Lat       *float64 `json:"lat"`
	Lon       *float64 `json:"lon"`
	Stars     string   `json:"stars"`
	Amenities []string `json:"amenities"`
	Images    []string `json:"image_urls"`
}

type Room struct {
	RoomID    string `json:"room_id"`
	Name      string `json:"name"`
	Amenities string `json:"amenities"`
}

// canonical_hotels.csv row
type Canonical struct {
	ID           string
	Name         string
	Address      string
	Lat, Lon     *float64
	Stars        string
	Amenities    []string
	Images       []string
	SourceIDA    string
	SourceIDB    string
	SourceCount  int
	MatchStage   string
	MatchMethod  string
	Confidence   float64
	NameCos      string
	AddrCos      string
	AmenCos      string
	CombinedScr  string
	DistanceM    string
	AIReason     string
}

// canonical_rooms.csv row
type CanonRoom struct {
	CanonicalRoomID string
	CanonicalHotel  string
	Status          string
	RoomIDA, NameA  string
	RoomIDB, NameB  string
	NameCos         string
	AmenCos         string
	RoomScore       string
	Confidence      float64
	MergedName      string
}

// review_queue.csv row (for near-miss candidates)
type ReviewRow struct {
	A, B         string
	NameA, NameB string
	AddressA     string
	AddressB     string
	DistanceM    string
	CombinedScr  string
	Decision     string
}

type Store struct {
	Canon      []*Canonical
	CanonByID  map[string]*Canonical
	SrcA       map[string]*SourceHotel
	SrcB       map[string]*SourceHotel
	RoomsA     map[string][]Room
	RoomsB     map[string][]Room
	CanonRooms map[string][]*CanonRoom // by canonical_hotel_id
	// near-miss: review rows indexed by each source id
	ReviewByA map[string][]*ReviewRow
	ReviewByB map[string][]*ReviewRow
	AIVerdict map[string]string // "A|B" -> decision (same/different/"")
	AIReason  map[string]string
}

func parseFloatPtr(s string) *float64 {
	s = strings.TrimSpace(s)
	if s == "" {
		return nil
	}
	if v, err := strconv.ParseFloat(s, 64); err == nil {
		return &v
	}
	return nil
}

func splitPipe(s string) []string {
	s = strings.TrimSpace(s)
	if s == "" {
		return []string{}
	}
	parts := strings.Split(s, "|")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// readCSV returns header index map + rows.
func readCSV(path string) ([]map[string]string, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	r := csv.NewReader(f)
	r.FieldsPerRecord = -1
	header, err := r.Read()
	if err != nil {
		return nil, err
	}
	var rows []map[string]string
	for {
		rec, err := r.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, err
		}
		m := make(map[string]string, len(header))
		for i, h := range header {
			if i < len(rec) {
				m[h] = rec[i]
			}
		}
		rows = append(rows, m)
	}
	return rows, nil
}

func loadSourceHotels(path string) (map[string]*SourceHotel, error) {
	rows, err := readCSV(path)
	if err != nil {
		return nil, err
	}
	out := make(map[string]*SourceHotel, len(rows))
	for _, m := range rows {
		out[m["id"]] = &SourceHotel{
			ID: m["id"], Name: m["name"], Address: m["address"],
			Lat: parseFloatPtr(m["lat"]), Lon: parseFloatPtr(m["lon"]),
			Stars:     m["stars"],
			Amenities: splitPipe(m["amenities"]),
			Images:    splitPipe(m["image_urls"]),
		}
	}
	return out, nil
}

func loadRooms(path string) (map[string][]Room, error) {
	rows, err := readCSV(path)
	if err != nil {
		return nil, err
	}
	out := make(map[string][]Room)
	for _, m := range rows {
		out[m["hotel_id"]] = append(out[m["hotel_id"]], Room{
			RoomID: m["room_id"], Name: m["name"], Amenities: m["amenities"]})
	}
	return out, nil
}

func LoadStore(dataDir string) (*Store, error) {
	out := filepath.Join(dataDir, "out")
	s := &Store{
		CanonByID: map[string]*Canonical{},
		ReviewByA: map[string][]*ReviewRow{},
		ReviewByB: map[string][]*ReviewRow{},
		AIVerdict: map[string]string{},
		AIReason:  map[string]string{},
	}

	var err error
	if s.SrcA, err = loadSourceHotels(filepath.Join(dataDir, "supplier_a.csv")); err != nil {
		return nil, err
	}
	if s.SrcB, err = loadSourceHotels(filepath.Join(dataDir, "supplier_b.csv")); err != nil {
		return nil, err
	}
	if s.RoomsA, err = loadRooms(filepath.Join(dataDir, "rooms_a.csv")); err != nil {
		return nil, err
	}
	if s.RoomsB, err = loadRooms(filepath.Join(dataDir, "rooms_b.csv")); err != nil {
		return nil, err
	}

	// canonical hotels
	crows, err := readCSV(filepath.Join(out, "canonical_hotels.csv"))
	if err != nil {
		return nil, err
	}
	for _, m := range crows {
		conf, _ := strconv.ParseFloat(m["confidence"], 64)
		sc, _ := strconv.Atoi(m["source_count"])
		c := &Canonical{
			ID: m["canonical_id"], Name: m["name"], Address: m["address"],
			Lat: parseFloatPtr(m["lat"]), Lon: parseFloatPtr(m["lon"]),
			Stars: m["stars"], Amenities: splitPipe(m["amenities"]),
			Images: splitPipe(m["image_urls"]), SourceIDA: m["source_id_a"],
			SourceIDB: m["source_id_b"], SourceCount: sc,
			MatchStage: m["match_stage"], MatchMethod: m["match_method"],
			Confidence: conf, NameCos: m["name_cos"], AddrCos: m["addr_cos"],
			AmenCos: m["amen_cos"], CombinedScr: m["combined_score"],
			DistanceM: m["distance_m"], AIReason: m["ai_reason"],
		}
		s.Canon = append(s.Canon, c)
		s.CanonByID[c.ID] = c
	}

	// canonical rooms
	s.CanonRooms = map[string][]*CanonRoom{}
	if rrows, err := readCSV(filepath.Join(out, "canonical_rooms.csv")); err == nil {
		for _, m := range rrows {
			conf, _ := strconv.ParseFloat(m["confidence"], 64)
			cr := &CanonRoom{
				CanonicalRoomID: m["canonical_room_id"],
				CanonicalHotel:  m["canonical_hotel_id"], Status: m["status"],
				RoomIDA: m["room_id_a"], NameA: m["name_a"],
				RoomIDB: m["room_id_b"], NameB: m["name_b"],
				NameCos: m["name_cos"], AmenCos: m["amen_cos"],
				RoomScore: m["room_score"], Confidence: conf,
				MergedName: m["merged_name"],
			}
			s.CanonRooms[cr.CanonicalHotel] = append(
				s.CanonRooms[cr.CanonicalHotel], cr)
		}
	}

	// review queue + near_misses -> near-miss candidates
	loadReview := func(path string) {
		if qrows, err := readCSV(path); err == nil {
			for _, m := range qrows {
				rr := &ReviewRow{
					A: m["hotel_id_a"], B: m["hotel_id_b"],
					NameA: m["name_a"], NameB: m["name_b"],
					AddressA: m["address_a"], AddressB: m["address_b"],
					DistanceM: m["distance_m"], CombinedScr: m["combined_score"],
					Decision: m["decision"],
				}
				s.ReviewByA[rr.A] = append(s.ReviewByA[rr.A], rr)
				s.ReviewByB[rr.B] = append(s.ReviewByB[rr.B], rr)
			}
		}
	}
	loadReview(filepath.Join(out, "review_queue.csv"))
	loadReview(filepath.Join(out, "near_misses.csv"))

	// ai decisions
	if arows, err := readCSV(filepath.Join(dataDir, "ai_decisions.csv")); err == nil {
		for _, m := range arows {
			key := m["hotel_id_a"] + "|" + m["hotel_id_b"]
			s.AIVerdict[key] = m["ai_decision"]
			s.AIReason[key] = m["ai_reason"]
		}
	}

	return s, nil
}
