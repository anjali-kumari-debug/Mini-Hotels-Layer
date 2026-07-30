package main

// Lightweight room-name/amenity normalizer: extracts structured attributes
// (bed type, occupancy, meal plan, view, smoking, AC, room class) from the
// messy supplier room strings. Rule-based; deterministic.

import (
	"regexp"
	"strconv"
	"strings"
)

type RoomAttributes struct {
	RoomClass string `json:"room_class,omitempty"` // deluxe, suite, executive...
	BedType   string `json:"bed_type,omitempty"`   // king, queen, twin, double...
	Occupancy int    `json:"occupancy,omitempty"`  // max guests/adults if stated
	View      string `json:"view,omitempty"`       // city, garden, pool...
	MealPlan  string `json:"meal_plan,omitempty"`  // breakfast, room_only
	Smoking   string `json:"smoking,omitempty"`    // smoking, non_smoking
	AC        string `json:"ac,omitempty"`         // ac, non_ac
}

var (
	reOccupancy = regexp.MustCompile(`(\d+)\s*(adults?|guests?|persons?|pax)`)
	reBed       = []struct {
		re  *regexp.Regexp
		val string
	}{
		{regexp.MustCompile(`\bking\b`), "king"},
		{regexp.MustCompile(`\bqueen\b`), "queen"},
		{regexp.MustCompile(`\btwin\b`), "twin"},
		{regexp.MustCompile(`\bdouble\b`), "double"},
		{regexp.MustCompile(`\bsingle\b`), "single"},
		{regexp.MustCompile(`\bsofa\b`), "sofa"},
	}
	reClass = []struct {
		re  *regexp.Regexp
		val string
	}{
		{regexp.MustCompile(`\bpresidential\b`), "presidential"},
		{regexp.MustCompile(`\bsuite\b`), "suite"},
		{regexp.MustCompile(`\bexecutive\b`), "executive"},
		{regexp.MustCompile(`\bdeluxe\b`), "deluxe"},
		{regexp.MustCompile(`\bsuperior\b`), "superior"},
		{regexp.MustCompile(`\bpremium\b`), "premium"},
		{regexp.MustCompile(`\bpremier\b`), "premier"},
		{regexp.MustCompile(`\bstudio\b`), "studio"},
		{regexp.MustCompile(`\bapartment\b`), "apartment"},
		{regexp.MustCompile(`\bfamily\b`), "family"},
		{regexp.MustCompile(`\bstandard\b`), "standard"},
		{regexp.MustCompile(`\bclassic\b`), "classic"},
	}
	reView = []struct {
		re  *regexp.Regexp
		val string
	}{
		{regexp.MustCompile(`\bcity view\b|\bcity\b`), "city"},
		{regexp.MustCompile(`\bgarden\b`), "garden"},
		{regexp.MustCompile(`\bpool\b`), "pool"},
		{regexp.MustCompile(`\bsea\b|\bocean\b`), "sea"},
		{regexp.MustCompile(`\blake\b`), "lake"},
		{regexp.MustCompile(`\bmountain\b`), "mountain"},
	}
)

// NormalizeRoom builds attributes from the combined room text (name + both
// supplier names + amenities).
func NormalizeRoom(texts ...string) RoomAttributes {
	t := strings.ToLower(strings.Join(texts, " "))
	a := RoomAttributes{}

	for _, c := range reClass {
		if c.re.MatchString(t) {
			a.RoomClass = c.val
			break
		}
	}
	for _, b := range reBed {
		if b.re.MatchString(t) {
			a.BedType = b.val
			break
		}
	}
	for _, v := range reView {
		if v.re.MatchString(t) {
			a.View = v.val
			break
		}
	}
	if m := reOccupancy.FindStringSubmatch(t); m != nil {
		if n, err := strconv.Atoi(m[1]); err == nil {
			a.Occupancy = n
		}
	}
	switch {
	case strings.Contains(t, "breakfast") || strings.Contains(t, "w/ breakfast"):
		a.MealPlan = "breakfast"
	}
	switch {
	case strings.Contains(t, "non-smoking") || strings.Contains(t, "non smoking"):
		a.Smoking = "non_smoking"
	case strings.Contains(t, "smoking"):
		a.Smoking = "smoking"
	}
	switch {
	case strings.Contains(t, "non ac") || strings.Contains(t, "non-ac"):
		a.AC = "non_ac"
	case regexp.MustCompile(`\bac\b|air condition`).MatchString(t):
		a.AC = "ac"
	}
	return a
}
