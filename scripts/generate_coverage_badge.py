import json
from pathlib import Path


def main() -> None:
	coverage_report = json.loads(Path("coverage.json").read_text(encoding="utf-8"))
	percentage = round(coverage_report["totals"]["percent_covered"])
	label = f"{percentage}%"
	if percentage < 50:
		color = "#e05d44"
	elif percentage < 70:
		color = "#fe7d37"
	elif percentage < 80:
		color = "#dfb317"
	elif percentage < 90:
		color = "#a4a61d"
	else:
		color = "#4c1"
	label_width = 62
	value_width = max(31, len(label) * 7 + 10)
	width = label_width + value_width
	svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" role="img" aria-label="coverage: {label}">
	<title>coverage: {label}</title>
	<clipPath id="r"><rect width="{width}" height="20" rx="3"/></clipPath>
	<g clip-path="url(#r)">
	<rect width="{label_width}" height="20" fill="#555"/>
	<rect x="{label_width}" width="{value_width}" height="20" fill="{color}"/>
	<text x="{label_width // 2}" y="14" fill="#fff" text-anchor="middle" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">coverage</text>
	<text x="{label_width + value_width // 2}" y="14" fill="#fff" text-anchor="middle" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">{label}</text>
	</g>
	</svg>
	"""
	Path("coverage.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
	main()
