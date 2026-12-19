use File::Basename qw(basename dirname);
use File::Path qw(make_path remove_tree);
use File::Copy qw(copy);
use Cwd qw(getcwd);
use File::Spec;

our $claimlink_main;
die "latexmkrc: set \$claimlink_main before loading claimlink/latexmkrc.pl\n"
    unless defined $claimlink_main;

$pdf_mode = 1;
$do_cd = 1;

my $main = $claimlink_main;
my $stem = basename($main, '.tex');
my $claims = 'claimlink/claims.tex';
my $flat = "build/$stem.tex";

my %value;
my %path;
my %figure;

sub strip_comment {
    my ($line) = @_;
    my $pos = 0;
    while (($pos = index($line, '%', $pos)) >= 0) {
        my ($n, $i) = (0, $pos - 1);
        while ($i >= 0 && substr($line, $i, 1) eq '\\') { $n++; $i--; }
        return (substr($line, 0, $pos), substr($line, $pos)) if $n % 2 == 0;
        $pos++;
    }
    return ($line, '');
}

sub read_claims {
    open my $cf, '<', $claims or die "flatten: $claims: $!";
    while (<$cf>) {
        $value{$1}{$2} = $3
            if /^\\expandafter\\def\\csname (clv|clunit|cldesc)\@([^\\\s]+)\\endcsname\{(.*)\}\s*$/;
        $path{$1} = $2
            if /^\\expandafter\\def\\csname clpath\@([^\\\s]+)\\endcsname\{(.*)\}\s*$/;
    }
    close $cf;
}

sub read_file {
    my ($file) = @_;
    open my $fh, '<', $file or die "flatten: $file: $!";
    my $text = do { local $/; <$fh> };
    close $fh;
    return $text;
}

sub claim_value {
    my ($kind, $key, $src) = @_;
    die "flatten: unknown claim key '$key' in $src\n" unless exists $value{clv}{$key};
    return $value{$kind}{$key} // '';
}

sub artifact_path {
    my ($key, $src) = @_;
    die "flatten: unknown artifact key '$key' in $src\n" unless exists $path{$key};
    return $path{$key};
}

sub flatten_text {
    my ($tex, $src) = @_;
    $tex =~ s{\\input\{\Q$claims\E\}}{}g;
    my @lines;
    for my $line (split /(?<=\n)/, $tex) {
        my ($code, $comment) = strip_comment($line);
        $code =~ s/\\clcite\{([^}]*)\}/
            exists $value{clv}{$1} || exists $path{$1}
                ? '' : die "flatten: unknown key '$1' in \\clcite in $src\n"/ge;
        $code =~ s/\\(?:clvalue|clv)\*?\{([^}]*)\}/claim_value('clv', $1, $src)/ge;
        $code =~ s/\\clunit\*?\{([^}]*)\}/claim_value('clunit', $1, $src)/ge;
        $code =~ s/\\cldesc\*?\{([^}]*)\}/claim_value('cldesc', $1, $src)/ge;
        $code =~ s!\\clfig\*?(?:\[([^\]]*)\])?\{([^}]*)\}!
            my ($options, $key) = ($1, $2);
            $figure{$key} = 1;
            my $file = basename(artifact_path($key, $src));
            "\\includegraphics" . (defined $options ? "[$options]" : '') . "{$file}"!ge;
        die "flatten: unhandled ClaimLink command \\$1 in $src\n"
            if $code =~ /\\(clv|clvalue|clcite|clunit|cldesc|cltable|clusage|clfig|claimlinkusagefile|claimlinkusageself)\b/;
        $code =~ s!\\cltab\{([^}]*)\}!
            my $table = artifact_path($1, $src);
            flatten_text(read_file($table), $table)!ge;
        push @lines, $code . $comment;
    }
    return join '', @lines;
}

sub copy_flat {
    my ($src) = @_;
    return unless -f $src;
    copy($src, 'build/' . basename($src)) or die "latexmkrc: cannot copy $src: $!\n";
}

sub copy_support {
    my $tex = join '', map { (strip_comment($_))[0] } split /(?<=\n)/, read_file($main);
    copy_flat("$1.cls") if $tex =~ /\\documentclass(?:\[[^\]]*\])?\{([^}]*)\}/;
    copy_flat($_) for glob('*.sty');
    copy_flat("$1.bst") while $tex =~ /\\bibliographystyle\{([^}]*)\}/g;
    while ($tex =~ /\\bibliography\{([^}]*)\}/g) {
        copy_flat("$_.bib") for split /\s*,\s*/, $1;
    }
    copy_flat($path{$_}) for keys %figure;
}

my $clean = grep { /^-[cC]$/ } @ARGV;
unless ($ENV{CLAIMLINK_SOURCE_BUILD} || $clean) {
    my $main_build = 0;
    push @ARGV, $main unless grep { !/^-/ } @ARGV;
    @ARGV = map {
        !/^-/ && basename($_) eq $main && $_ ne $flat ? do { $main_build = 1; $flat } : $_
    } @ARGV;
    if ($main_build) {
        remove_tree('build');
        make_path('build');
        unlink "$stem.pdf";
        my $root = getcwd();
        my $build = File::Spec->rel2abs('build');
        $success_cmd = "cp -f '$build/$stem.pdf' '$root/$stem.pdf'";
        read_claims();
        my $tex = flatten_text(read_file($main), $main);
        open my $of, '>', $flat or die "flatten: $flat: $!";
        print $of $tex;
        close $of;
        copy_support();
    }
}

1;
