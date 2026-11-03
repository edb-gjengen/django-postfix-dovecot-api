from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import IntegrityError, transaction

from dpdapi.models import Alias, Domain


class Command(BaseCommand):
    help = "Import aliases for a single domain at a time, which is the domain of the first source address."

    def add_arguments(self, parser):
        parser.add_argument("filename", nargs="?")

    def handle(self, *args, filename=None, **options):
        if filename is None:
            self.stdout.write("Missing argument")
        elif not Path(filename).exists():
            self.stdout.write(f"{filename} does not exist")
        else:
            self.import_file(filename)

    def import_file(self, filename):
        new_aliases = []
        counts = {"imported": 0, "existing": 0}
        with Path(filename).open() as f:
            for line in f:
                if line.startswith("*: "):
                    continue  # Skip catch all

                source, destinations = line.strip().split(": ")
                for destination in destinations.split(","):
                    if destination.startswith('"|') or "-admin@" in destination:
                        continue  # Skip mailman-aliases
                    new_aliases.append(Alias(source=source, destination=destination))

        if not new_aliases:
            self.stdout.write("No aliases found")
            return

        # Assumes that every alias is in the same domain
        domain_name = new_aliases[0].source.split("@")[1]
        domain, created = Domain.objects.get_or_create(name=domain_name)
        if created:
            self.stdout.write(f"Created domain {domain.name}.")

        # Try to create, log if exists. Slow but works
        for alias in new_aliases:
            alias.domain = domain
            try:
                with transaction.atomic():
                    alias.save()
                counts["imported"] += 1
            except IntegrityError:
                counts["existing"] += 1
                self.stdout.write(f"Could not import '{alias.source}={alias.destination}', already exists.")

        self.stdout.write(
            f"Imported {counts['imported']}, skipped {counts['existing']} existing, total {len(new_aliases)}"
        )
